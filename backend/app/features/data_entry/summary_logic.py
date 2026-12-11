"""Pure rules of GET /entries/summary (HE-1): which periods a clock-hour window selects, and what a set of feeders holds in them.

No database, no clock: the service passes the periods (with their state at the server's `now`) and the stored statuses."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from app.features.data_entry import periods as pr
from app.features.data_entry.workflow import Status


def window_hours(hour_from: int | None, hour_to: int | None) -> frozenset[int] | None:
    """The Asia/Dhaka clock hours a request selects. None = the whole operational day. One bound alone = that hour (an operator
    picks "11:00"). from > to wraps past midnight, for a day that starts in the evening: 22..2 = {22, 23, 0, 1, 2}."""
    if hour_from is None and hour_to is None:
        return None
    a = hour_from if hour_from is not None else hour_to
    b = hour_to if hour_to is not None else hour_from
    assert a is not None and b is not None
    return frozenset((a + i) % 24 for i in range((b - a) % 24 + 1))


def select_periods(
    periods: Sequence[pr.PeriodState], hours: frozenset[int] | None, timezone: str
) -> list[pr.PeriodState]:
    """The periods whose START falls in one of `hours` on the wall clock of `timezone` (15/30/60-minute grids alike)."""
    if hours is None:
        return list(periods)
    tz = ZoneInfo(timezone)
    return [p for p in periods if p.start_at.astimezone(tz).hour in hours]


@dataclass
class Counts:
    feeders: int = 0
    cells: int = 0  # feeders x selected periods that can still be written or hold a value (SUPERSEDED excluded)
    not_entered: int = 0  # ended, no entry
    late: int = 0  # of not_entered: past the grace deadline, a write now needs a reason
    not_open: int = 0  # not ended yet, no entry
    draft: int = 0
    submitted: int = 0
    approved: int = 0
    corrected: int = 0
    locked: int = 0


_STATUS_FIELD = {s.value: s.value.lower() for s in Status}


def count(
    feeder_ids: Iterable[int],
    periods: Sequence[pr.PeriodState],
    status_of: Mapping[tuple[int, datetime], str],
) -> Counts:
    """Count every (feeder, period) cell. `status_of` maps (feeder_id, period_start_at) to the stored entry status; a missing
    key is a cell with no entry. A SUPERSEDED period (U-5) is not a cell: it can never be written."""
    cells = [p for p in periods if p.state != pr.SUPERSEDED]
    c = Counts()
    for f in feeder_ids:
        c.feeders += 1
        for p in cells:
            c.cells += 1
            st = status_of.get((f, p.start_at))
            if st is None:
                if p.state == pr.NOT_ENDED:
                    c.not_open += 1
                else:
                    c.not_entered += 1
                    c.late += p.state == pr.ENDED_LATE
            else:
                name = _STATUS_FIELD[st]
                setattr(c, name, getattr(c, name) + 1)
    return c
