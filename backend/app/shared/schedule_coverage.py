"""U-7 (B8): is a PBS covered by a schedule on a business date, and if not, why not? PURE.

A PBS is never given a schedule automatically (U-7): the absence of one must be visible instead. "Unscheduled" is judged for a
DATE, not just "has no row", because an assignment that has ended or has not started yet leaves the PBS unscheduled that day.
Ranges are inclusive and a missing end date is open-ended (the same convention as the assignment tables).
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum


class CoverageStatus(StrEnum):
    COVERED = "COVERED"                # an assignment covers the date
    NEVER_ASSIGNED = "NEVER_ASSIGNED"  # the PBS has no assignment of this kind at all
    STARTS_LATER = "STARTS_LATER"      # every assignment starts after the date
    ENDED = "ENDED"                    # every assignment ended before the date
    GAP = "GAP"                        # assignments exist before and after the date but none covers it


@dataclass(frozen=True)
class Span:
    effective_from: date
    effective_to: date | None


@dataclass(frozen=True)
class Coverage:
    status: CoverageStatus
    next_start: date | None  # earliest start after the date (when one exists)
    last_end: date | None    # latest end before the date (when one exists)

    @property
    def unscheduled(self) -> bool:
        return self.status is not CoverageStatus.COVERED


def coverage_on(spans: Iterable[Span], day: date) -> Coverage:
    spans = list(spans)
    if not spans:
        return Coverage(CoverageStatus.NEVER_ASSIGNED, None, None)
    if any(s.effective_from <= day and (s.effective_to is None or day <= s.effective_to) for s in spans):
        return Coverage(CoverageStatus.COVERED, None, None)
    starts_after = [s.effective_from for s in spans if s.effective_from > day]
    ends_before = [s.effective_to for s in spans if s.effective_to is not None and s.effective_to < day]
    next_start = min(starts_after) if starts_after else None
    last_end = max(ends_before) if ends_before else None
    if next_start is not None and last_end is not None:
        return Coverage(CoverageStatus.GAP, next_start, last_end)
    if next_start is not None:
        return Coverage(CoverageStatus.STARTS_LATER, next_start, None)
    return Coverage(CoverageStatus.ENDED, None, last_end)
