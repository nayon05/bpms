"""U-12 (B7): reconstruct PBS TOU schedule assignments "as known at" an instant from the append-only history. PURE.

A report can state which schedule applied to a PBS on a business date AND which assignment records it relied on, so a result is
reproducible after later changes. An assignment is known as of the latest history event recorded at or before the instant; a
CANCELLED event removes it. History before migration 0028 was never recorded (the SNAPSHOT is stamped with the migration time).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime

CANCELLED = "CANCELLED"


class AmbiguousAssignmentError(ValueError):
    """More than one assignment of the PBS covers the date: the overlap constraint should make this impossible."""


@dataclass(frozen=True)
class HistoryEvent:
    assignment_id: int
    revision_no: int
    event: str
    pbs_id: int
    tou_schedule_version_id: int
    effective_from: date
    effective_to: date | None
    recorded_at: datetime


@dataclass(frozen=True)
class KnownAssignment:
    assignment_id: int
    pbs_id: int
    tou_schedule_version_id: int
    effective_from: date
    effective_to: date | None
    known_since: datetime  # when this state of the assignment was recorded


def _aware(value: datetime, what: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{what} must be timezone-aware")
    return value


def assignments_as_known_at(
    events: Iterable[HistoryEvent], at: datetime, pbs_id: int | None = None
) -> list[KnownAssignment]:
    """Assignments (optionally one PBS) as the history stood at `at`, ordered by PBS, start date and id."""
    _aware(at, "at")
    latest: dict[int, HistoryEvent] = {}
    for e in events:
        if _aware(e.recorded_at, "recorded_at") > at or (pbs_id is not None and e.pbs_id != pbs_id):
            continue
        cur = latest.get(e.assignment_id)
        if cur is None or e.revision_no > cur.revision_no:
            latest[e.assignment_id] = e
    known = [
        KnownAssignment(
            e.assignment_id,
            e.pbs_id,
            e.tou_schedule_version_id,
            e.effective_from,
            e.effective_to,
            e.recorded_at,
        )
        for e in latest.values()
        if e.event != CANCELLED
    ]
    return sorted(known, key=lambda k: (k.pbs_id, k.effective_from, k.assignment_id))


def assignment_on(
    known: Iterable[KnownAssignment], pbs_id: int, day: date
) -> KnownAssignment | None:
    """The assignment of `pbs_id` whose inclusive range covers `day`, or None (the PBS had no schedule that day)."""
    hits = [
        k
        for k in known
        if k.pbs_id == pbs_id
        and k.effective_from <= day
        and (k.effective_to is None or day <= k.effective_to)
    ]
    if len(hits) > 1:
        raise AmbiguousAssignmentError(
            f"PBS {pbs_id} has {len(hits)} assignments covering {day.isoformat()}"
        )
    return hits[0] if hits else None
