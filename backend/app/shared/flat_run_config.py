"""U-8: the flat-run threshold is ONE global setting, measured in elapsed time, versioned like the grace period (U-5).
PURE (no clock, DB, framework).

* Bounds 60 minutes to 7 days inclusive, default 24 hours (owner decision 2026-12-09). The value is elapsed time, not a number
  of readings: with 60-minute periods, 24 hours is still 24 consecutive identical readings.
* Versions are immutable and ordered by `effective_from`. A scan uses the version in force at the SCAN instant (the database
  clock) and every flag records that version number and threshold, so each flag is reproducible. A change never deletes or
  edits an existing flag.
* A new version must take effect strictly in the future and after every existing version (no overlap, no conflict); the
  seeded baseline (version 1) can never be cancelled, a later version only before it takes effect. The DB trigger (migration
  0029) enforces the same.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from app.shared import versioned_setting as vs

FLAT_RUN_MIN_MINUTES = 60
FLAT_RUN_MAX_MINUTES = 7 * 24 * 60
FLAT_RUN_DEFAULT_MINUTES = 24 * 60

FlatRunNotConfiguredError = (
    vs.NotConfiguredError
)  # no version in force (the seeded baseline makes this a configuration fault)


@dataclass(frozen=True)
class FlatRunVersion:
    version_no: int
    effective_from: datetime  # aware
    threshold_minutes: int


def threshold_problem(minutes: object) -> str | None:
    """None when `minutes` is an acceptable threshold (an integer, inclusive 60 to 10080). A bool is not an integer here."""
    if isinstance(minutes, bool) or not isinstance(minutes, int):
        return "threshold_minutes must be a whole number of minutes"
    if minutes < FLAT_RUN_MIN_MINUTES:
        return f"threshold_minutes must be at least {FLAT_RUN_MIN_MINUTES}"
    if minutes > FLAT_RUN_MAX_MINUTES:
        return f"threshold_minutes must be at most {FLAT_RUN_MAX_MINUTES}"
    return None


def version_in_force(versions: Sequence[FlatRunVersion], instant: datetime) -> FlatRunVersion:
    """The version with the latest `effective_from` not after `instant` (a version applies from its first instant)."""
    return vs.in_force(versions, instant, "flat-run threshold")


def new_version_problem(
    versions: Sequence[FlatRunVersion],
    threshold_minutes: object,
    effective_from: datetime,
    now: datetime,
) -> tuple[str, str] | None:
    """(code, message) when a new version may not be created, else None. Codes: threshold_out_of_range, effective_in_past,
    effective_conflict, nothing_to_change."""
    bad = threshold_problem(threshold_minutes)
    if bad:
        return ("threshold_out_of_range", bad)
    timing = vs.timing_problem(versions, effective_from, now, "threshold")
    if timing:
        return timing
    last = vs.latest(versions)
    if last is not None and threshold_minutes == last.threshold_minutes:
        return (
            "nothing_to_change",
            f"The latest version already sets {last.threshold_minutes} minutes",
        )
    return None


def may_cancel(version: FlatRunVersion, now: datetime, first_version_no: int) -> bool:
    """A version can be cancelled only before it takes effect, and the seeded baseline never."""
    return vs.may_cancel(version, now, first_version_no)
