"""D-07: the holiday feature from the ONE central holiday calendar (PURE: no clock, DB or framework).

`target_is_holiday` = 1 when the Asia/Dhaka (target timezone) date of the target interval's START is a holiday in the calendar
revision the caller pinned, 0 when it is not, and NaN when that date lies outside the declared coverage: an uncovered date is
UNKNOWN, never 'no holiday'. Hourly intervals never cross midnight, so the start date is the date of every minute (B6).
Training pins the revision and coverage in force at the extraction instant; a forecast uses the ones in force at the forecast moment.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from app.ml.errors import HolidayCoverageError

HOLIDAY_COLUMN = "target_is_holiday"


@dataclass(frozen=True)
class HolidayContext:
    holidays: frozenset[date]
    covered_from: date | None  # None = nothing declared as covered
    covered_to: date | None
    calendar_revision: int
    coverage_version: int | None
    timezone: str

    def covers(self, d: date) -> bool:
        return (
            self.covered_from is not None
            and self.covered_to is not None
            and self.covered_from <= d <= self.covered_to
        )

    def spec(self) -> dict[str, object]:
        """What a model or forecast records about the calendar it used."""
        return {
            "calendar_revision": self.calendar_revision,
            "coverage_version": self.coverage_version,
            "covered_from": self.covered_from.isoformat() if self.covered_from else None,
            "covered_to": self.covered_to.isoformat() if self.covered_to else None,
            "timezone": self.timezone,
        }


def local_dates(target_ts: pd.Series, timezone: str) -> pd.Series:
    """Business-timezone calendar date of each (tz-aware) interval start."""
    return pd.to_datetime(target_ts).dt.tz_convert(timezone).dt.date


def holiday_flags(target_ts: pd.Series, ctx: HolidayContext) -> pd.Series:
    """1.0 holiday, 0.0 not, NaN outside the declared coverage."""
    days = local_dates(target_ts, ctx.timezone)
    covered = days.map(ctx.covers).astype(bool)
    flag = days.map(lambda d: 1.0 if d in ctx.holidays else 0.0).astype(float)
    return flag.where(covered, np.nan)


def require_covered(rows: pd.DataFrame, ctx: HolidayContext, purpose: str) -> None:
    """Every row about to be used must have a known flag; otherwise refuse, naming the uncovered dates."""
    missing = rows[rows[HOLIDAY_COLUMN].isna()]
    if missing.empty:
        return
    days = sorted(set(local_dates(missing["target_ts"], ctx.timezone)))
    declared = (
        f"{ctx.covered_from.isoformat()} to {ctx.covered_to.isoformat()}"
        if ctx.covered_from and ctx.covered_to
        else "nothing"
    )
    raise HolidayCoverageError(
        f"{purpose} needs the holiday calendar for {days[0].isoformat()} to {days[-1].isoformat()} ({len(days)} uncovered "
        f"day(s)), but the declared coverage is {declared}. A Super Admin must complete the calendar and declare its coverage."
    )


def holiday_days_in(rows: pd.DataFrame, ctx: HolidayContext) -> int:
    """Distinct holiday dates among the rows' targets (to say honestly how few examples a model saw)."""
    days = set(local_dates(rows["target_ts"], ctx.timezone))
    return len(days & ctx.holidays)
