import re
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from app.core.exceptions import Conflict, Forbidden, Invalid
from app.core.permissions import ROLE_PERMISSIONS, Perm, RoleName
from app.features.data_entry.workflow import (
    ALLOWED_STATUS_PAIRS,
    action_permission,
    TRANSITIONS,
    Action,
    Status,
    check_actor_rules,
    SelfApprovalDenied,
    check_reason,
    resolve,
    submit_problems,
)
from app.shared.timezone import business_today


def test_happy_path_and_destinations() -> None:
    assert resolve(Action.SUBMIT, Status.DRAFT).to is Status.SUBMITTED
    assert resolve(Action.APPROVE, Status.SUBMITTED).to is Status.APPROVED
    assert resolve(Action.CORRECT, Status.APPROVED).to is Status.CORRECTED
    assert resolve(Action.APPROVE, Status.CORRECTED).to is Status.APPROVED
    assert resolve(Action.LOCK, Status.APPROVED).to is Status.LOCKED
    assert resolve(Action.UNLOCK, Status.LOCKED).to is Status.CORRECTED


def test_every_other_combination_is_rejected() -> None:
    allowed = set(TRANSITIONS)
    for action in Action:
        for status in Status:
            if (action, status) not in allowed:
                with pytest.raises(Conflict):
                    resolve(action, status)


def test_locked_entries_only_allow_unlock() -> None:
    assert [a for a in Action if (a, Status.LOCKED) in TRANSITIONS] == [Action.UNLOCK]


def test_reason_rules() -> None:
    for action, status in (
        (Action.RETURN, Status.SUBMITTED),
        (Action.CORRECT, Status.APPROVED),
        (Action.UNLOCK, Status.LOCKED),
    ):
        t = resolve(action, status)
        with pytest.raises(Invalid):
            check_reason(t, "  ")
        check_reason(t, "meter re-read")
    check_reason(resolve(Action.SUBMIT, Status.DRAFT), None)  # no reason needed


def test_only_correct_edits_values() -> None:
    assert {k for k, t in TRANSITIONS.items() if t.edits_values} == {
        (Action.CORRECT, Status.APPROVED),
        (Action.CORRECT, Status.CORRECTED),
    }


def test_separation_of_duties_is_unconditional() -> None:
    """D-03: no flag and no role parameter exist, so no setting and no role can switch the rule off."""
    import inspect

    assert list(inspect.signature(check_actor_rules).parameters) == [
        "action",
        "current",
        "actor_id",
        "submitted_by",
        "last_changed_by",
    ]
    with pytest.raises(SelfApprovalDenied) as e:
        check_actor_rules(Action.APPROVE, Status.SUBMITTED, 5, 5, None)
    assert (
        e.value.party == "submitter"
        and e.value.status_code == 403
        and e.value.code == "self_approval_denied"
    )
    check_actor_rules(Action.APPROVE, Status.SUBMITTED, 6, 5, None)


def test_a_corrected_entry_needs_an_approver_who_is_neither_the_submitter_nor_the_latest_corrector() -> (
    None
):
    with pytest.raises(SelfApprovalDenied) as e:
        check_actor_rules(Action.APPROVE, Status.CORRECTED, 7, 5, 7)  # the corrector
    assert e.value.party == "corrector"
    with pytest.raises(SelfApprovalDenied) as e2:
        check_actor_rules(Action.APPROVE, Status.CORRECTED, 5, 5, 7)  # the original submitter
    assert e2.value.party == "submitter"
    check_actor_rules(Action.APPROVE, Status.CORRECTED, 8, 5, 7)  # a third person
    check_actor_rules(
        Action.APPROVE, Status.CORRECTED, 6, None, None
    )  # unknown history cannot be matched


def test_the_rule_applies_to_approvals_only_and_a_submitted_entry_ignores_the_last_changer() -> (
    None
):
    for action, status in (
        (Action.LOCK, Status.APPROVED),
        (Action.SUBMIT, Status.DRAFT),
        (Action.CORRECT, Status.APPROVED),
    ):
        check_actor_rules(action, status, 5, 5, 5)
    check_actor_rules(
        Action.APPROVE, Status.SUBMITTED, 7, 5, 7
    )  # (the corrector rule is for CORRECTED entries)


def test_permissions_match_role_split() -> None:
    for (action, _), t in TRANSITIONS.items():
        holders = {r for r, ps in ROLE_PERMISSIONS.items() if t.perm in ps}
        assert RoleName.SUPER_ADMIN in holders
        if action in (Action.APPROVE, Action.RETURN, Action.CORRECT, Action.LOCK):
            assert (
                RoleName.PBS_OPERATOR not in holders and RoleName.PBS_REPORT_VIEWER not in holders
            )
        if action is Action.UNLOCK:
            assert holders == {RoleName.SUPER_ADMIN}
    assert Perm.ENTRIES_SUBMIT in ROLE_PERMISSIONS[RoleName.PBS_OPERATOR]


def test_submit_needs_at_least_one_value() -> None:
    assert submit_problems({"received_from_grid_mw": None, "demand_mw": None})
    assert not submit_problems({"loadshed_mw": 0})  # zero is a real value


def test_db_trigger_pairs_match_workflow_table() -> None:
    sql = (
        Path(__file__).resolve().parents[2] / "migrations/versions/0009_entry_state_guard.py"
    ).read_text()
    block = sql[sql.index("NOT IN (") : sql.index("THEN", sql.index("NOT IN ("))]
    pairs = set(re.findall(r"\('([A-Z]+)', ?'([A-Z]+)'\)", block))
    assert pairs == set(ALLOWED_STATUS_PAIRS) and len(pairs) == 8


def test_business_today_uses_dhaka_not_utc() -> None:
    now = datetime(2026, 3, 31, 20, 30, tzinfo=UTC)  # 02:30 on 1 April in Dhaka (UTC+6)
    assert business_today("Asia/Dhaka", now) == date(2026, 4, 1)
    assert business_today("UTC", now) == date(2026, 3, 31)


def test_each_action_has_one_permission() -> None:
    assert {a: action_permission(a) for a in Action} == {
        Action.SUBMIT: Perm.ENTRIES_SUBMIT,
        Action.APPROVE: Perm.ENTRIES_APPROVE,
        Action.RETURN: Perm.ENTRIES_APPROVE,
        Action.CORRECT: Perm.ENTRIES_CORRECT,
        Action.LOCK: Perm.ENTRIES_LOCK,
        Action.UNLOCK: Perm.ENTRIES_UNLOCK,
    }
