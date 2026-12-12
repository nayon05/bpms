"""Pure helpers for reporting (no framework or DB imports)."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from app.core.exceptions import Invalid
from app.shared.hour_window import window_hours

STATUS_VALUES = ("DRAFT", "SUBMITTED", "APPROVED", "CORRECTED", "LOCKED")
MAX_DAYS = {"HOURLY": 31, "DAILY": 366, "MONTHLY": 731, "SUMMARY": 366, "PERIOD": 366}

# Feeder values are independent contributions, so summing feeders to the PBS hour is correct (decision AGG-1,
# docs/decisions.md, 2026-12-09): no warning about the aggregation any more.
WARNINGS = (
    "entered_demand_* is historical operator-entered demand only (blank for hours with server-derived entries, DEM-1); official demand is Local Generation + Received from Grid + Load Shed + Loss "
    "(official_demand_*), reported only for hours where every entry has all four components.",
    "MW values are instantaneous readings; no energy (MWh) is derived.",
    "Hours are Asia/Dhaka clock hours of the period start. For periods shorter than 60 minutes a feeder's hour is the mean of "
    "its periods and is used only when every period of the hour is present (GATE-2); otherwise it is missing, never partly filled.",
)


@dataclass(frozen=True)
class PlaceQuery:
    """REP-2: the place filters a caller asked for (ids as sent; NOT yet checked against the scope).
    They only narrow what the scope allows: the service resolves each id against the scope (404 outside it)."""

    zone_id: int | None = None
    pbs_id: int | None = None
    grid_id: int | None = None
    feeder_id: int | None = None
    hour_from: int | None = (
        None  # REP-2 R-1b: Asia/Dhaka clock hour of the period start, 0-23 (see window_hours)
    )
    hour_to: int | None = None

    @property
    def hours(self) -> frozenset[int] | None:
        return window_hours(self.hour_from, self.hour_to)

    def with_entity_id(self, entity: str, entity_id: int | None) -> "PlaceQuery":
        """The older `entity_id` parameter (TOU, export) names the filter of the report's own entity kind."""
        if entity_id is None:
            return self
        field = {"pbs": "pbs_id", "grid": "grid_id", "zone": "zone_id", "feeder": "feeder_id"}[
            entity
        ]
        current = getattr(self, field)
        if current is not None and current != entity_id:
            raise Invalid(f"entity_id and {field} name different {entity} records")
        return PlaceQuery(**{**self.as_dict(), field: entity_id})

    def as_dict(self) -> dict[str, int | None]:
        return {
            "zone_id": self.zone_id,
            "pbs_id": self.pbs_id,
            "grid_id": self.grid_id,
            "feeder_id": self.feeder_id,
            "hour_from": self.hour_from,
            "hour_to": self.hour_to,
        }


@dataclass(frozen=True)
class PlaceFilter:
    """A PlaceQuery resolved against the caller's scope: `pbs_ids` None = every PBS (ALL scope only), otherwise the PBS to
    include (always inside the scope); zone/grid/feeder ids are known to be visible to the caller."""

    pbs_ids: frozenset[int] | None
    zone_id: int | None = None
    grid_id: int | None = None
    feeder_id: int | None = None
    hours: frozenset[int] | None = None  # None = the whole day


# REP-2 R-7 (Late entries): what the report counts and what it cannot know.
LATE_WARNINGS = (
    "Lateness is decided by the server clock when a value is written: a write is late when it arrives more than the grace "
    "period after its period ended. A late first recording and each later late edit are counted separately.",
    "Entries recorded before lateness was tracked (backfilled legacy rows) are counted as not judged and left out of the late "
    "share; they are never treated as on time.",
    "All entry statuses are counted unless statuses are chosen: lateness is about when values were recorded, not whether they "
    "were approved.",
)
LATE_REASONS_SHOWN = 3


def late_pct(late: int, judged: int) -> Decimal | None:
    """Late first recordings as a percentage of the entries that were judged; None when none were judged (never 0)."""
    if judged <= 0:
        return None
    return (Decimal(late) * 100 / Decimal(judged)).quantize(Decimal("0.01"))


HOUR_WINDOW_WARNING = (
    "An hour filter is applied: averages, maxima, the highest official demand and completeness cover the selected clock hours "
    "only. The highest official demand is the highest hour inside the selection, not the day's peak demand."
)


def period_clock_hour(n: int, day_start_minute: int, period_minutes: int) -> int:
    """The Asia/Dhaka clock hour in which period n (1-based) of an operational day starts (Bangladesh has no DST)."""
    return ((day_start_minute + (n - 1) * period_minutes) % 1440) // 60


def periods_in_window(
    expected: int, day_start_minute: int, period_minutes: int, hours: frozenset[int] | None
) -> list[int]:
    """Period numbers 1..expected whose start falls in one of `hours` (all of them without a window). The SQL coverage CTE
    counts the same periods with the same formula (reports/repository._FD_CTE)."""
    return [
        n
        for n in range(1, expected + 1)
        if hours is None or period_clock_hour(n, day_start_minute, period_minutes) in hours
    ]


def validate_range(date_from: date, date_to: date, kind: str) -> None:
    if date_to < date_from:
        raise Invalid("date_to must not be before date_from")
    span = (date_to - date_from).days + 1
    if span > MAX_DAYS[kind]:
        raise Invalid(
            f"Range too large for a {kind.lower()} report: at most {MAX_DAYS[kind]} days (got {span})"
        )


def cap_range(date_from: date, date_to: date, today: date) -> tuple[date, date] | None:
    """Exclude the current day (and the future) from completeness: not all of today's periods are due yet.
    Returns None when nothing remains."""
    capped_to = min(date_to, today - timedelta(days=1))
    return None if capped_to < date_from else (date_from, capped_to)


def parse_statuses(raw: Iterable[str] | None, default: Iterable[str]) -> tuple[str, ...]:
    values = [v.strip().upper() for v in (raw or []) if v and v.strip()] or [
        v.strip().upper() for v in default
    ]
    bad = [v for v in values if v not in STATUS_VALUES]
    if bad:
        raise Invalid(f"Unknown status: {', '.join(sorted(set(bad)))}")
    seen: list[str] = []
    for v in values:
        if v not in seen:
            seen.append(v)
    return tuple(seen)


def q3(value: Decimal | float | int | None) -> Decimal | None:
    """Round to 3 decimals (MW precision) for presentation of averages."""
    if value is None:
        return None
    return Decimal(str(value)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def completeness_pct(present: int, expected: int) -> Decimal | None:
    """None when nothing is expected (never report 100% or 0% for an empty denominator)."""
    if expected <= 0:
        return None
    return (Decimal(present) * 100 / Decimal(expected)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def missing_periods(present: Iterable[int] | None, expected: int) -> list[int]:
    """Period numbers 1..expected without an eligible entry (Task 10: any grid; on the 00:00/60 grid period n is hour n - 1)."""
    have = {n for n in (present or []) if 1 <= n <= expected}
    return [n for n in range(1, expected + 1) if n not in have]


def period_ranges(numbers: Iterable[int], day_start_minute: int, period_minutes: int) -> str:
    """Missing periods as Asia/Dhaka wall-clock ranges, merged when consecutive: [1,2,3,6] on 00:00/60 -> '00:00-03:00,05:00-06:00'.
    A range is [start, end) and is the same whatever the label convention (BEGINNING/ENDING); an end at midnight is 24:00."""

    def hhmm(minute: int, end: bool) -> str:
        m = minute % 1440
        if end and m == 0:
            return "24:00"
        return f"{m // 60:02d}:{m % 60:02d}"

    ns = sorted(set(numbers))
    parts: list[str] = []
    i = 0
    while i < len(ns):
        j = i
        while j + 1 < len(ns) and ns[j + 1] == ns[j] + 1:
            j += 1
        start = day_start_minute + (ns[i] - 1) * period_minutes
        end = day_start_minute + ns[j] * period_minutes
        parts.append(f"{hhmm(start, False)}-{hhmm(end, True)}")
        i = j + 1
    return ",".join(parts)
