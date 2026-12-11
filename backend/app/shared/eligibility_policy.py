"""D-02: which entry statuses count as evidence in reports and ML. ONE global, versioned policy (owner decisions 2026-12-09).
PURE (no clock, DB, framework).

* Default (seeded baseline, version 1): APPROVED, CORRECTED, LOCKED.
* A policy may include SUBMITTED, APPROVED, CORRECTED and LOCKED, NEVER DRAFT (a value still being typed is not evidence).
* The register's PENDING and REJECTED are not BPMS states: PENDING = SUBMITTED (awaiting approval), REJECTED = an entry
  returned to DRAFT. The policy is an include-list, so every status it does not name is excluded.
* Versioned like the grace period (U-5, app/shared/versioned_setting.py): immutable, future-only, ordered; the baseline is
  never cancelled. Reports use the version in force at request time and echo it; a training run records the version in force
  at extraction, the statuses it actually used, and how many entries each other status excluded.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from app.shared import versioned_setting as vs

WORKFLOW_ORDER = (
    "DRAFT",
    "SUBMITTED",
    "APPROVED",
    "CORRECTED",
    "LOCKED",
)  # pinned to data_entry.workflow.Status by a test
ELIGIBLE_CHOICES = ("SUBMITTED", "APPROVED", "CORRECTED", "LOCKED")
DEFAULT_ELIGIBLE = ("APPROVED", "CORRECTED", "LOCKED")
NEVER_ELIGIBLE = ("DRAFT",)

EligibilityNotConfiguredError = vs.NotConfiguredError


@dataclass(frozen=True)
class EligibilityVersion:
    version_no: int
    effective_from: datetime  # aware
    statuses: tuple[str, ...]


def canonical(statuses: Iterable[str]) -> tuple[str, ...]:
    """The statuses in workflow order (so equal sets always compare and display the same)."""
    chosen = set(statuses)
    return tuple(s for s in WORKFLOW_ORDER if s in chosen)


def statuses_problem(statuses: object) -> str | None:
    """None when `statuses` is a non-empty list of distinct eligible-able statuses."""
    if not isinstance(statuses, (list, tuple)) or not all(isinstance(s, str) for s in statuses):
        return "statuses must be a list of entry statuses"
    if not statuses:
        return "at least one status must be eligible"
    if len(set(statuses)) != len(statuses):
        return "statuses must be unique"
    never = sorted(set(statuses) & set(NEVER_ELIGIBLE))
    if never:
        return f"{', '.join(never)} can never count as evidence"
    unknown = sorted(set(statuses) - set(ELIGIBLE_CHOICES))
    if unknown:
        return f"unknown status: {', '.join(unknown)}"
    return None


def version_in_force(
    versions: Sequence[EligibilityVersion], instant: datetime
) -> EligibilityVersion:
    return vs.in_force(versions, instant, "eligibility policy")


def new_version_problem(
    versions: Sequence[EligibilityVersion],
    statuses: object,
    effective_from: datetime,
    now: datetime,
) -> tuple[str, str] | None:
    """(code, message) when a new version may not be created, else None. Codes: statuses_invalid, effective_in_past,
    effective_conflict, nothing_to_change."""
    bad = statuses_problem(statuses)
    if bad:
        return ("statuses_invalid", bad)
    timing = vs.timing_problem(versions, effective_from, now, "eligibility policy")
    if timing:
        return timing
    last = vs.latest(versions)
    assert isinstance(statuses, (list, tuple))
    if last is not None and set(statuses) == set(last.statuses):
        return (
            "nothing_to_change",
            f"The latest version already counts {', '.join(canonical(last.statuses))}",
        )
    return None


def may_cancel(version: EligibilityVersion, now: datetime, first_version_no: int) -> bool:
    return vs.may_cancel(version, now, first_version_no)


def exclusion_counts(entry_statuses: Iterable[str], eligible: Iterable[str]) -> dict[str, int]:
    """How many entries each NON-eligible status excluded, in workflow order (zero counts omitted). Unknown values are counted
    under their own name, never dropped."""
    keep = set(eligible)
    counts = Counter(s for s in entry_statuses if s not in keep)
    order = {s: i for i, s in enumerate(WORKFLOW_ORDER)}
    return {s: counts[s] for s in sorted(counts, key=lambda s: (order.get(s, len(order)), s))}
