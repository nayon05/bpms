"""Pure reassignment planning (no DB). The database exclusion constraint and triggers remain the backstop.

Date semantics: ranges are INCLUSIVE [from, to]; to=None means open-ended.
"""

from dataclasses import dataclass
from datetime import date, timedelta

from app.core.exceptions import Conflict


@dataclass(frozen=True)
class AssignmentView:
    id: int
    pbs_id: int
    effective_from: date
    effective_to: date | None


@dataclass(frozen=True)
class ReassignPlan:
    truncate_id: int | None
    truncate_to: date | None
    new_from: date
    new_to: date | None


def covers(a: AssignmentView, day: date) -> bool:
    return a.effective_from <= day and (a.effective_to is None or day <= a.effective_to)


def ranges_overlap(f1: date, t1: date | None, f2: date, t2: date | None) -> bool:
    return (t1 is None or f2 <= t1) and (t2 is None or f1 <= t2)


def plan_reassignment(
    existing: list[AssignmentView], new_pbs_id: int, new_from: date, new_to: date | None = None
) -> ReassignPlan:
    if new_to is not None and new_to < new_from:
        raise Conflict("effective_to must not be before effective_from")
    current = next((a for a in existing if covers(a, new_from)), None)
    truncate_id: int | None = None
    truncate_to: date | None = None
    if current is not None:
        if current.pbs_id == new_pbs_id:
            raise Conflict("Feeder is already assigned to this PBS on that date")
        if current.effective_from >= new_from:
            raise Conflict(
                "An assignment already starts on or after that date; correct it instead of reassigning"
            )
        truncate_id, truncate_to = current.id, new_from - timedelta(days=1)
    for other in existing:
        if other is current:
            continue
        if ranges_overlap(new_from, new_to, other.effective_from, other.effective_to):
            raise Conflict("The new period would overlap another assignment of this feeder")
    return ReassignPlan(truncate_id, truncate_to, new_from, new_to)
