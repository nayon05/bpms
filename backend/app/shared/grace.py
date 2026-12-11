"""U-10 / U-5: the grace period is ONE global setting, versioned, with controlled effective dates. PURE (no clock, DB, framework).

* Bounds 5 to 60 minutes inclusive, default 15 (the engine owns the constants).
* No PBS-specific and no schedule-specific override exists: this module has no PBS or schedule parameter.
* Versions are immutable and ordered by `effective_from`. The grace that applies to a PERIOD is the version in force at the
  period's END instant, so a later change never moves the deadline of a period that has already ended (no silent rewriting of
  history) and the answer for any period is reproducible from the append-only version list.
* A new version must take effect strictly in the future and after every existing version (so the effective ranges can never
  overlap or conflict); the DB enforces the same with a trigger.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from app.shared.operational_time import GRACE_MAX_MINUTES, GRACE_MIN_MINUTES, NaiveDatetimeError


class GraceNotConfiguredError(Exception):
    """No grace version is in force at the instant (the seeded baseline starts long ago, so this is a configuration fault)."""


@dataclass(frozen=True)
class GraceVersion:
    version_no: int
    effective_from: datetime  # aware
    grace_minutes: int


def grace_problem(minutes: object) -> str | None:
    """None when `minutes` is an acceptable grace value (an integer, inclusive 5 to 60). A bool is not an integer here."""
    if isinstance(minutes, bool) or not isinstance(minutes, int):
        return "grace_minutes must be a whole number of minutes"
    if minutes < GRACE_MIN_MINUTES:
        return f"grace_minutes must be at least {GRACE_MIN_MINUTES}"
    if minutes > GRACE_MAX_MINUTES:
        return f"grace_minutes must be at most {GRACE_MAX_MINUTES}"
    return None


def _aware(value: datetime, what: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise NaiveDatetimeError(f"{what} must be timezone-aware")
    return value


def grace_in_force(versions: Sequence[GraceVersion], instant: datetime) -> GraceVersion:
    """The version with the latest `effective_from` not after `instant` (a version applies from its first instant)."""
    _aware(instant, "instant")
    chosen: GraceVersion | None = None
    for v in versions:
        if _aware(v.effective_from, "effective_from") <= instant and (
            chosen is None or v.effective_from > chosen.effective_from
        ):
            chosen = v
    if chosen is None:
        raise GraceNotConfiguredError(
            "No grace-period version is in force at " + instant.isoformat()
        )
    return chosen


def new_version_problem(
    versions: Sequence[GraceVersion], grace_minutes: object, effective_from: datetime, now: datetime
) -> tuple[str, str] | None:
    """(code, message) when a new version may not be created, else None. Codes: grace_out_of_range, effective_in_past,
    effective_conflict, nothing_to_change."""
    bad = grace_problem(grace_minutes)
    if bad:
        return ("grace_out_of_range", bad)
    _aware(effective_from, "effective_from")
    _aware(now, "now")
    if effective_from <= now:
        return (
            "effective_in_past",
            "A grace change must take effect in the future; history is never rewritten",
        )
    if versions:
        latest = max(versions, key=lambda v: v.effective_from)
        if effective_from <= latest.effective_from:
            return (
                "effective_conflict",
                "A new grace version must take effect after every existing version "
                f"(the latest starts {latest.effective_from.isoformat()}); cancel that one first",
            )
        if grace_minutes == latest.grace_minutes:
            return (
                "nothing_to_change",
                f"The latest version already sets {latest.grace_minutes} minutes",
            )
    return None


def may_cancel(version: GraceVersion, now: datetime, first_version_no: int) -> bool:
    """A version can be cancelled only before it takes effect, and the seeded baseline never."""
    return version.version_no != first_version_no and _aware(
        version.effective_from, "effective_from"
    ) > _aware(now, "now")
