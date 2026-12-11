"""D-02: the central, versioned entry-eligibility policy (pure rules in app/shared/eligibility_policy.py)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.features.data_entry.workflow import Status
from app.shared.eligibility_policy import (
    DEFAULT_ELIGIBLE,
    ELIGIBLE_CHOICES,
    WORKFLOW_ORDER,
    EligibilityNotConfiguredError,
    EligibilityVersion,
    canonical,
    exclusion_counts,
    may_cancel,
    new_version_problem,
    statuses_problem,
    version_in_force,
)
from app.shared.operational_time import NaiveDatetimeError

NOW = datetime(2026, 12, 9, 6, 0, tzinfo=UTC)
BASE = EligibilityVersion(1, datetime(2000, 1, 1, tzinfo=UTC), DEFAULT_ELIGIBLE)


def test_the_vocabulary_is_the_workflow_and_the_default_is_the_approved_one():
    assert WORKFLOW_ORDER == tuple(
        s.value for s in Status
    )  # no PENDING / REJECTED states exist (mapped, D-02)
    assert DEFAULT_ELIGIBLE == ("APPROVED", "CORRECTED", "LOCKED")
    assert ELIGIBLE_CHOICES == ("SUBMITTED", "APPROVED", "CORRECTED", "LOCKED")


@pytest.mark.parametrize(
    "ok", [["APPROVED"], ["LOCKED", "APPROVED"], ["SUBMITTED", "APPROVED", "CORRECTED", "LOCKED"]]
)
def test_non_empty_sets_of_eligible_able_statuses_are_accepted(ok: list[str]):
    assert statuses_problem(ok) is None


@pytest.mark.parametrize(
    "bad, why",
    [
        ([], "at least one"),
        (["DRAFT"], "never count"),
        (["APPROVED", "DRAFT"], "never count"),
        (["PENDING"], "unknown"),
        (["REJECTED"], "unknown"),
        (["APPROVED", "APPROVED"], "unique"),
        ("APPROVED", "list"),
        ([1], "list"),
        (None, "list"),
    ],
)
def test_draft_unknown_duplicate_and_malformed_sets_are_refused(bad: object, why: str):
    assert why in (statuses_problem(bad) or "")


def test_canonical_order_is_the_workflow_order():
    assert canonical(["LOCKED", "SUBMITTED", "APPROVED"]) == ("SUBMITTED", "APPROVED", "LOCKED")


def test_the_version_in_force_is_the_latest_that_has_started():
    later = EligibilityVersion(2, NOW + timedelta(days=1), ("APPROVED", "LOCKED"))
    assert version_in_force([BASE, later], NOW) == BASE
    assert version_in_force([later, BASE], NOW + timedelta(days=1)) == later
    with pytest.raises(EligibilityNotConfiguredError):
        version_in_force([later], NOW)
    with pytest.raises(NaiveDatetimeError):
        version_in_force([BASE], NOW.replace(tzinfo=None))


def test_a_new_version_must_be_valid_in_the_future_after_every_other_and_a_real_change():
    soon = NOW + timedelta(hours=1)
    assert new_version_problem([BASE], ["APPROVED", "LOCKED"], soon, NOW) is None
    assert new_version_problem([BASE], ["DRAFT"], soon, NOW)[0] == "statuses_invalid"
    assert new_version_problem([BASE], ["APPROVED", "LOCKED"], NOW, NOW)[0] == "effective_in_past"
    assert (
        new_version_problem([BASE], ["LOCKED", "CORRECTED", "APPROVED"], soon, NOW)[0]
        == "nothing_to_change"
    )  # same set
    scheduled = EligibilityVersion(2, NOW + timedelta(days=3), ("APPROVED",))
    assert (
        new_version_problem([BASE, scheduled], ["LOCKED"], NOW + timedelta(days=3), NOW)[0]
        == "effective_conflict"
    )
    assert (
        new_version_problem([BASE, scheduled], ["APPROVED"], NOW + timedelta(days=4), NOW)[0]
        == "nothing_to_change"
    )
    assert new_version_problem([BASE, scheduled], ["LOCKED"], NOW + timedelta(days=4), NOW) is None


def test_only_a_future_non_baseline_version_can_be_cancelled():
    assert may_cancel(BASE, NOW, 1) is False
    assert (
        may_cancel(EligibilityVersion(2, NOW + timedelta(seconds=1), ("APPROVED",)), NOW, 1) is True
    )
    assert may_cancel(EligibilityVersion(2, NOW, ("APPROVED",)), NOW, 1) is False


def test_exclusions_are_counted_per_status_in_workflow_order_and_unknown_values_are_kept():
    seen = [
        "APPROVED",
        "DRAFT",
        "SUBMITTED",
        "DRAFT",
        "LOCKED",
        "CORRECTED",
        "SUBMITTED",
        "DRAFT",
        "ODD",
    ]
    assert exclusion_counts(seen, DEFAULT_ELIGIBLE) == {"DRAFT": 3, "SUBMITTED": 2, "ODD": 1}
    assert list(exclusion_counts(seen, DEFAULT_ELIGIBLE)) == ["DRAFT", "SUBMITTED", "ODD"]
    assert exclusion_counts(seen, ["APPROVED", "CORRECTED", "LOCKED", "SUBMITTED"]) == {
        "DRAFT": 3,
        "ODD": 1,
    }
    assert exclusion_counts([], DEFAULT_ELIGIBLE) == {}
