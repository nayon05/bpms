"""Feeder-based forecast aggregation (decisions GF-1..GF-15, plan revision 2). Pure: no database, no FastAPI.

ONE input set and ONE rule set for every level:

* Selection (GF-15, GF-5/ZF-2): `select_forecasts` keeps at most ONE forecast per (feeder, hour): the given target and lead time
  were filtered by the caller; among several model versions the latest `generated_at` wins, then the highest model version id.
  Every level aggregates this same selection, so a feeder-hour can never enter two totals of one hierarchy.
* Attribution (GF-10): a feeder-hour belongs to the PBS of the assignment effective on the hour's OPERATIONAL date under that
  PBS's schedule (inclusive ranges, NULL end = open). Assignments of a feeder never overlap (database exclusion), so at most one
  applies; should two claim one clock hour (a reassignment between PBS with different day starts) the later assignment wins.
* Counting (GF-9a): a feeder-hour without an effective assignment counts in NO aggregate. Expected feeders = the active
  feeders attributed to the group in that hour; an inactive but attributed feeder joins only in an hour it has a forecast.
* Status (GF-3, C6-R): COMPLETE = every expected feeder has a forecast (the value is the total); PARTIAL = the exact Decimal sum
  of the available feeders only, never a total; MISSING = no value (never zero). A level's status comes from its own feeder set.
* Grid and PBS are parallel views of the same feeder-hours (GF-15): groups are defined by a membership test, never by adding
  another group's result.
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from enum import StrEnum
from zoneinfo import ZoneInfo

from app.shared.operational_time import OPERATIONAL_TIMEZONE

HOUR = timedelta(hours=1)


class HourStatus(StrEnum):
    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    MISSING = "MISSING"


@dataclass(frozen=True)
class FeederRef:
    id: int
    code: str
    name: str
    is_active: bool
    grid_id: int


@dataclass(frozen=True)
class AssignmentSpan:
    feeder_id: int
    pbs_id: int
    effective_from: date
    effective_to: date | None  # inclusive; None = open-ended


@dataclass(frozen=True)
class FeederForecast:
    """One stored feeder forecast row (`power_forecasts` with `feeder_id`), kept for source traceability."""

    forecast_id: int
    feeder_id: int
    target_definition_id: int
    target_ts: datetime  # the hour START
    horizon_hours: int
    predicted_mw: Decimal
    model_version_id: int
    generated_at: datetime
    forecast_origin: datetime
    data_quality_status: str
    input_cutoff: datetime | None = None
    holiday_calendar_revision: int | None = None
    holiday_coverage_version: int | None = None


@dataclass(frozen=True)
class Source:
    feeder: FeederRef
    pbs_id: int
    forecast: FeederForecast


@dataclass(frozen=True)
class AggHour:
    hour_start_at: datetime
    status: HourStatus
    forecast_mw: Decimal | None
    expected: tuple[tuple[FeederRef, int], ...]  # (feeder, attributed PBS)
    sources: tuple[Source, ...]
    missing: tuple[tuple[FeederRef, int], ...]
    # forecasts of feeders that belong to the group by their static key (Grid, BREB) but had no PBS assignment in that hour:
    # listed for traceability, never summed (GF-9a)
    excluded_unassigned: tuple[FeederForecast, ...] = ()

    @property
    def available_feeder_count(self) -> int:
        return len(self.sources)

    @property
    def total_feeder_count(self) -> int:
        return len(self.expected)


DayStart = Callable[
    [int, date], int
]  # (pbs_id, operational date) -> day start, minutes after local midnight
Member = Callable[[FeederRef, int], bool]  # (feeder, attributed PBS) -> in the group?


def no_schedule(_pbs_id: int, _day: date) -> int:
    """U-1: without an operational schedule every day starts at 00:00."""
    return 0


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


def window_hours(start: datetime, end: datetime) -> list[datetime]:
    """Clock-hour starts in [start, end) (both aware; `start` on an hour boundary)."""
    out, t = [], start.astimezone(UTC)
    stop = end.astimezone(UTC)
    while t < stop:
        out.append(t)
        t += HOUR
    return out


def operational_date(
    hour_start: datetime, pbs_id: int, day_start: DayStart, tz: str = OPERATIONAL_TIMEZONE
) -> date:
    """The operational date of `pbs_id` that owns the clock hour starting at `hour_start` (Task 10: date D owns
    [start of D, start of D+1), each start = local midnight + that date's day start)."""
    zone = ZoneInfo(tz)
    local = hour_start.astimezone(zone)
    for d in (local.date(), local.date() - timedelta(days=1), local.date() + timedelta(days=1)):
        begin = datetime.combine(d, time(0), tzinfo=zone) + timedelta(minutes=day_start(pbs_id, d))
        nxt = d + timedelta(days=1)
        finish = datetime.combine(nxt, time(0), tzinfo=zone) + timedelta(
            minutes=day_start(pbs_id, nxt)
        )
        if begin <= local < finish:
            return d
    raise ValueError(f"no operational date of PBS {pbs_id} owns {hour_start.isoformat()}")


def assigned_pbs(
    hour_start: datetime,
    spans: Sequence[AssignmentSpan],
    day_start: DayStart = no_schedule,
    tz: str = OPERATIONAL_TIMEZONE,
) -> int | None:
    """GF-10: the PBS one feeder is assigned to in that hour, or None (GF-9a: the hour counts nowhere)."""
    hits: list[AssignmentSpan] = []
    for s in spans:
        d = operational_date(hour_start, s.pbs_id, day_start, tz)
        if s.effective_from <= d and (s.effective_to is None or d <= s.effective_to):
            hits.append(s)
    if not hits:
        return None
    return max(hits, key=lambda s: s.effective_from).pbs_id


def attribute(
    hours: Iterable[datetime],
    feeders: Iterable[FeederRef],
    spans: Iterable[AssignmentSpan],
    day_start: DayStart = no_schedule,
    tz: str = OPERATIONAL_TIMEZONE,
) -> dict[tuple[int, datetime], int]:
    """(feeder id, hour start) -> attributed PBS, for assigned feeder-hours only."""
    by_feeder: dict[int, list[AssignmentSpan]] = {}
    for s in spans:
        by_feeder.setdefault(s.feeder_id, []).append(s)
    hs = list(hours)
    out: dict[tuple[int, datetime], int] = {}
    for f in feeders:
        mine = by_feeder.get(f.id, [])
        if not mine:
            continue
        for h in hs:
            pbs = assigned_pbs(h, mine, day_start, tz)
            if pbs is not None:
                out[(f.id, h)] = pbs
    return out


def select_forecasts(rows: Iterable[FeederForecast]) -> dict[tuple[int, datetime], FeederForecast]:
    """GF-15: at most one forecast per (feeder, hour): latest generated_at, then highest model version id, then highest row id.
    The caller passes rows of ONE target definition and ONE selection basis (one lead time, or one forecast origin)."""
    best: dict[tuple[int, datetime], FeederForecast] = {}
    targets: set[int] = set()
    for r in rows:
        targets.add(r.target_definition_id)
        key = (r.feeder_id, r.target_ts)
        cur = best.get(key)
        rank = (r.generated_at, r.model_version_id, r.forecast_id)
        if cur is None or rank > (cur.generated_at, cur.model_version_id, cur.forecast_id):
            best[key] = r
    if len(targets) > 1:
        raise ValueError("forecasts of several target definitions cannot be aggregated together")
    return best


def aggregate_hour(
    hour_start: datetime,
    feeders: Sequence[FeederRef],
    attribution: Mapping[tuple[int, datetime], int],
    forecasts: Mapping[tuple[int, datetime], FeederForecast],
    member: Member,
    static_member: Callable[[FeederRef], bool] | None = None,
) -> AggHour:
    """One group's hour. `member(feeder, pbs)` decides membership of an ATTRIBUTED feeder-hour; `static_member(feeder)`, when
    given, names the feeders that belong to the group regardless of assignment (Grid, BREB) so their unassigned forecasts are
    listed as excluded."""
    seen: set[int] = set()
    expected: list[tuple[FeederRef, int]] = []
    sources: list[Source] = []
    missing: list[tuple[FeederRef, int]] = []
    excluded: list[FeederForecast] = []
    for f in feeders:
        if f.id in seen:
            raise ValueError(f"feeder {f.id} is listed twice")
        seen.add(f.id)
        fc = forecasts.get((f.id, hour_start))
        if fc is not None and (fc.feeder_id != f.id or fc.target_ts != hour_start):
            raise ValueError(f"forecast {fc.forecast_id} is keyed under the wrong feeder or hour")
        pbs = attribution.get((f.id, hour_start))
        if pbs is None:
            if fc is not None and static_member is not None and static_member(f):
                excluded.append(fc)
            continue
        if not member(f, pbs):
            continue
        if not f.is_active and fc is None:
            continue  # GF-9a: an inactive feeder is expected only when it has a forecast
        expected.append((f, pbs))
        if fc is None:
            missing.append((f, pbs))
        else:
            sources.append(Source(f, pbs, fc))
    if not sources:
        status, value = HourStatus.MISSING, None
    else:
        status = HourStatus.PARTIAL if missing else HourStatus.COMPLETE
        value = sum((s.forecast.predicted_mw for s in sources), Decimal(0))
    return AggHour(
        hour_start, status, value, tuple(expected), tuple(sources), tuple(missing), tuple(excluded)
    )


def aggregate(
    hours: Sequence[datetime],
    feeders: Sequence[FeederRef],
    attribution: Mapping[tuple[int, datetime], int],
    forecasts: Mapping[tuple[int, datetime], FeederForecast],
    member: Member,
    static_member: Callable[[FeederRef], bool] | None = None,
) -> list[AggHour]:
    """Every hour of `hours`, each with its own completeness. A forecast for an hour outside `hours` is refused."""
    wanted = set(hours)
    for _fid, ts in forecasts:
        if ts not in wanted:
            raise ValueError(f"forecast for {ts.isoformat()} is outside the requested hours")
    return [
        aggregate_hour(h, feeders, attribution, forecasts, member, static_member) for h in hours
    ]


# ---- the four levels (membership tests) ---------------------------------------------------------
def grid_member(grid_id: int) -> tuple[Member, Callable[[FeederRef], bool]]:
    return (lambda f, _pbs: f.grid_id == grid_id), (lambda f: f.grid_id == grid_id)


def pbs_member(pbs_id: int) -> Member:
    return lambda _f, pbs: pbs == pbs_id


def zone_member(zone_pbs_ids: frozenset[int]) -> Member:
    return lambda _f, pbs: pbs in zone_pbs_ids


def breb_member() -> tuple[Member, Callable[[FeederRef], bool]]:
    return (lambda _f, _pbs: True), (lambda _f: True)
