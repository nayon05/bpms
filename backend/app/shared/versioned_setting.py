"""U-5: the rules shared by every global, versioned setting (flat-run threshold U-8, entry eligibility policy D-02). PURE.

* Versions are immutable and ordered by `effective_from`; the version that applies at an instant is the one with the latest
  `effective_from` not after it.
* A new version must take effect strictly in the future and after every existing version (ranges never overlap), and must
  actually change the value.
* Only a version that has not taken effect yet can be cancelled, and the seeded baseline never.
The grace period (app/shared/grace.py, B1) predates this module and keeps its own verified copy of the same rules.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from app.shared.operational_time import NaiveDatetimeError


class Versioned(Protocol):
    @property
    def version_no(self) -> int: ...

    @property
    def effective_from(self) -> datetime: ...


class NotConfiguredError(Exception):
    """No version is in force at the instant (a seeded baseline starts long ago, so this is a configuration fault)."""


def aware(value: datetime, what: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise NaiveDatetimeError(f"{what} must be timezone-aware")
    return value


def in_force[V: Versioned](versions: Sequence[V], instant: datetime, what: str) -> V:
    """The version with the latest `effective_from` not after `instant` (a version applies from its first instant)."""
    aware(instant, "instant")
    chosen: V | None = None
    for v in versions:
        if aware(v.effective_from, "effective_from") <= instant and (
            chosen is None or v.effective_from > chosen.effective_from
        ):
            chosen = v
    if chosen is None:
        raise NotConfiguredError(f"No {what} version is in force at {instant.isoformat()}")
    return chosen


def timing_problem(
    versions: Sequence[Versioned],
    effective_from: datetime,
    now: datetime,
    what: str,
) -> tuple[str, str] | None:
    """(code, message) when a new version may not start at `effective_from`. Codes: effective_in_past, effective_conflict."""
    aware(effective_from, "effective_from")
    aware(now, "now")
    if effective_from <= now:
        return (
            "effective_in_past",
            f"A {what} change must take effect in the future; history is never rewritten",
        )
    if versions:
        latest = max(versions, key=lambda v: v.effective_from)
        if effective_from <= latest.effective_from:
            return (
                "effective_conflict",
                f"A new {what} version must take effect after every existing version "
                f"(the latest starts {latest.effective_from.isoformat()}); cancel that one first",
            )
    return None


def latest[V: Versioned](versions: Sequence[V]) -> V | None:
    return max(versions, key=lambda v: v.effective_from) if versions else None


def may_cancel(version: Versioned, now: datetime, first_version_no: int) -> bool:
    """A version can be cancelled only before it takes effect, and the seeded baseline never."""
    return version.version_no != first_version_no and aware(
        version.effective_from, "effective_from"
    ) > aware(now, "now")
