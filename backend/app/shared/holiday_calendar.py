"""U-9: the ONE national holiday calendar, versioned. PURE (no clock, DB or framework).

The calendar is an append-only log of ADD and REVOKE revisions (migration 0027). The calendar "as of revision N" is the set of
holiday dates added at or before N and not revoked at or before N. A report records the revision it used, so the same result
can be reproduced later even after the calendar is amended; an amendment never rewrites an earlier result.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

ADD = "ADD"
REVOKE = "REVOKE"


class UnknownRevisionError(ValueError):
    """The requested revision is beyond the latest one (or negative)."""


@dataclass(frozen=True)
class CalendarEvent:
    revision_no: int
    action: str  # ADD | REVOKE
    entry_id: int
    holiday_date: date


def latest_revision(events: Iterable[CalendarEvent]) -> int:
    """0 for a calendar that has never been changed."""
    return max((e.revision_no for e in events), default=0)


def active_entries_as_of(events: Sequence[CalendarEvent], revision_no: int) -> dict[int, date]:
    """entry id -> holiday date, for the calendar as it stood after revision `revision_no` (0 = before any change)."""
    if revision_no < 0 or revision_no > latest_revision(events):
        raise UnknownRevisionError(
            f"revision {revision_no} does not exist (latest is {latest_revision(events)})"
        )
    active: dict[int, date] = {}
    for e in sorted(events, key=lambda x: x.revision_no):
        if e.revision_no > revision_no:
            break
        if e.action == ADD:
            active[e.entry_id] = e.holiday_date
        elif e.action == REVOKE:
            active.pop(e.entry_id, None)
        else:
            raise ValueError(f"unknown calendar action {e.action!r}")
    return active


def holiday_dates_as_of(events: Sequence[CalendarEvent], revision_no: int) -> frozenset[date]:
    """The holiday dates a classification uses when it is pinned to `revision_no`."""
    return frozenset(active_entries_as_of(events, revision_no).values())


def is_retroactive(holiday_date: date, today: date) -> bool:
    """A change to a date that is today or already past alters (or may alter) how periods that already happened classify."""
    return holiday_date <= today


def retroactive_reason_problem(holiday_date: date, today: date, reason: str | None) -> str | None:
    """None when the change may proceed. A retroactive amendment needs an explicit, non-blank reason (U-9)."""
    if is_retroactive(holiday_date, today) and (reason is None or not reason.strip()):
        return (
            f"{holiday_date.isoformat()} is today or already past: a retroactive change to the holiday calendar "
            "needs an explicit reason"
        )
    return None
