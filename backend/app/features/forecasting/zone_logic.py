"""Zone forecast = sum of PBS forecasts (decision C6; rules ZF-1..ZF-4 in docs/decisions.md). Pure: no database, no FastAPI.

* Simple sum (ZF rule 2): the Zone value of an hour is the exact Decimal sum of the PBS forecasts available for that hour. No
  weighting, no averaging, no rounding; every PBS contributes at most once (inputs are keyed by PBS id).
* Missing is never zero (ZF rule 1): a PBS without a forecast is listed as missing, the hour is PARTIAL, and when no PBS has a
  forecast the hour is MISSING with no numeric value. A PARTIAL value is never presented as a complete Zone total.
* Expected PBS (ZF-4): every ACTIVE PBS of the Zone; an inactive PBS joins the hour's expected set only when it actually has a
  forecast for that hour (its forecast is real and belongs to the Zone), so the available count never exceeds the total.
* Hours (ZF-2): the 24 Asia/Dhaka clock hours of the forecast date; `target_ts` is the hour START (ml-pipeline: origin + horizon).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from enum import StrEnum
from zoneinfo import ZoneInfo

from app.shared.operational_time import OPERATIONAL_TIMEZONE

HOUR = timedelta(hours=1)


class ZoneHourStatus(StrEnum):
    COMPLETE = "COMPLETE"  # every expected PBS has a forecast: the value is the Zone total
    PARTIAL = "PARTIAL"  # some expected PBS are missing: the value is the sum of the available PBS only, NOT a Zone total
    MISSING = "MISSING"  # no PBS forecast at all (or no PBS to expect): no numeric value


@dataclass(frozen=True)
class ZonePbs:
    id: int
    code: str
    name: str
    is_active: bool


@dataclass(frozen=True)
class PbsHourForecast:
    """The one forecast chosen for a PBS and an hour (see repository: same target, same horizon, latest generated)."""

    pbs_id: int
    predicted_mw: Decimal
    model_version_id: int
    generated_at: datetime


@dataclass(frozen=True)
class ZoneHour:
    hour_start_at: datetime
    status: ZoneHourStatus
    forecast_mw: Decimal | None
    expected: tuple[ZonePbs, ...]
    sources: tuple[tuple[ZonePbs, PbsHourForecast], ...]
    missing: tuple[ZonePbs, ...]

    @property
    def available_pbs_count(self) -> int:
        return len(self.sources)

    @property
    def total_pbs_count(self) -> int:
        return len(self.expected)


def day_hours(day: date, tz: str = OPERATIONAL_TIMEZONE) -> list[datetime]:
    """The UTC starts of the clock hours whose local start falls on `day` (24 in Asia/Dhaka, which has no DST)."""
    zone = ZoneInfo(tz)
    start = datetime.combine(day, time(0), tzinfo=zone).astimezone(UTC)
    end = datetime.combine(day + timedelta(days=1), time(0), tzinfo=zone).astimezone(UTC)
    out, t = [], start
    while t < end:
        out.append(t)
        t += HOUR
    return out


def aggregate_hour(
    hour_start_at: datetime, zone_pbs: Sequence[ZonePbs], forecasts: Mapping[int, PbsHourForecast]
) -> ZoneHour:
    """One Zone hour from the Zone's PBS and the forecasts found for that hour, keyed by PBS id.

    A forecast of a PBS that is not in `zone_pbs` is refused (never summed into the wrong Zone)."""
    members = {p.id: p for p in zone_pbs}
    if len(members) != len(zone_pbs):
        raise ValueError("a PBS is listed twice in the Zone")
    for pbs_id, f in forecasts.items():
        if pbs_id not in members or f.pbs_id != pbs_id:
            raise ValueError(f"forecast of PBS {f.pbs_id} does not belong to this Zone")
    expected = tuple(p for p in zone_pbs if p.is_active or p.id in forecasts)
    sources = tuple((p, forecasts[p.id]) for p in expected if p.id in forecasts)
    missing = tuple(p for p in expected if p.id not in forecasts)
    if not sources:
        status, value = ZoneHourStatus.MISSING, None
    else:
        status = ZoneHourStatus.PARTIAL if missing else ZoneHourStatus.COMPLETE
        value = sum((f.predicted_mw for _, f in sources), Decimal(0))
    return ZoneHour(hour_start_at, status, value, expected, sources, missing)


def aggregate_day(
    hours: Sequence[datetime],
    zone_pbs: Sequence[ZonePbs],
    forecasts: Mapping[tuple[int, datetime], PbsHourForecast],
) -> list[ZoneHour]:
    """Every hour of the day, each with its own completeness; `forecasts` is keyed by (PBS id, hour start)."""
    by_hour: dict[datetime, dict[int, PbsHourForecast]] = {h: {} for h in hours}
    for (pbs_id, ts), f in forecasts.items():
        if ts not in by_hour:
            raise ValueError(f"forecast for {ts.isoformat()} is outside the requested day")
        by_hour[ts][pbs_id] = f
    return [aggregate_hour(h, zone_pbs, by_hour[h]) for h in hours]
