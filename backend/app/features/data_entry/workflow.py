"""Hourly-entry workflow (PURE). The DB trigger in migration 0009 enforces the same pairs.

Value edits: only in DRAFT (PATCH) or through a CORRECT action. Everything else changes status only.
The role->permission split is a proposal; the distinct-approver rule is configurable.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from app.core.exceptions import Conflict, Forbidden, Invalid
from app.core.permissions import Perm


class Status(StrEnum):
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    APPROVED = "APPROVED"
    CORRECTED = "CORRECTED"
    LOCKED = "LOCKED"


class Action(StrEnum):
    SUBMIT = "SUBMIT"
    APPROVE = "APPROVE"
    RETURN = "RETURN"
    CORRECT = "CORRECT"
    LOCK = "LOCK"
    UNLOCK = "UNLOCK"


@dataclass(frozen=True)
class Transition:
    to: Status
    perm: Perm
    reason_required: bool = False
    edits_values: bool = False


S, A = Status, Action
TRANSITIONS: dict[tuple[Action, Status], Transition] = {
    (A.SUBMIT, S.DRAFT): Transition(S.SUBMITTED, Perm.ENTRIES_SUBMIT),
    (A.APPROVE, S.SUBMITTED): Transition(S.APPROVED, Perm.ENTRIES_APPROVE),
    (A.APPROVE, S.CORRECTED): Transition(S.APPROVED, Perm.ENTRIES_APPROVE),
    (A.RETURN, S.SUBMITTED): Transition(S.DRAFT, Perm.ENTRIES_APPROVE, reason_required=True),
    (A.CORRECT, S.APPROVED): Transition(
        S.CORRECTED, Perm.ENTRIES_CORRECT, reason_required=True, edits_values=True
    ),
    (A.CORRECT, S.CORRECTED): Transition(
        S.CORRECTED, Perm.ENTRIES_CORRECT, reason_required=True, edits_values=True
    ),
    (A.LOCK, S.APPROVED): Transition(S.LOCKED, Perm.ENTRIES_LOCK),
    (A.LOCK, S.CORRECTED): Transition(S.LOCKED, Perm.ENTRIES_LOCK),
    (A.UNLOCK, S.LOCKED): Transition(S.CORRECTED, Perm.ENTRIES_UNLOCK, reason_required=True),
}

# Status-changing pairs (CORRECTED->CORRECTED is a value edit, not a status change).
ALLOWED_STATUS_PAIRS: frozenset[tuple[str, str]] = frozenset(
    (frm.value, t.to.value) for (_, frm), t in TRANSITIONS.items() if frm != t.to
)

# The values a client may write. demand_mw is NOT one of them (DEM-1): the database derives it (migration 0037).
VALUE_FIELDS = ("received_from_grid_mw", "local_generation_mw", "loadshed_mw", "loss_mw")
# loss_mw defaults to 0 on new entries, so it alone must not make an otherwise empty entry look "entered".
MEASUREMENT_FIELDS = tuple(f for f in VALUE_FIELDS if f != "loss_mw")


def action_permission(action: Action) -> Perm:
    """Permission required for an action, independent of the entry's current status."""
    perms = {t.perm for (a, _), t in TRANSITIONS.items() if a is action}
    assert len(perms) == 1, f"{action} must map to exactly one permission"
    return perms.pop()


def resolve(action: Action, current: Status) -> Transition:
    t = TRANSITIONS.get((action, current))
    if t is None:
        raise Conflict(f"Action {action.value} is not allowed while the entry is {current.value}")
    return t


def check_reason(t: Transition, reason: str | None) -> None:
    if t.reason_required and not (reason and reason.strip()):
        raise Invalid("A reason is required for this action")


class SelfApprovalDenied(Forbidden):
    """D-03: the approver is the submitter, or (for a corrected entry) the latest corrector. `party` says which."""

    code = "self_approval_denied"

    def __init__(self, party: str):
        self.party = party
        super().__init__(
            "The approver must be a different user from the one who submitted or corrected the entry"
        )


def check_actor_rules(
    action: Action,
    current: Status,
    actor_id: int,
    submitted_by: int | None,
    last_changed_by: int | None,
) -> None:
    """D-03, unconditional (no setting, no role exemption: SUPER_ADMIN and PBS_ADMIN are covered).

    The approver must differ from whoever submitted the entry. For a CORRECTED entry the approver must also differ from the
    latest corrector (`last_changed_by`, the user of the last change). Applies to approvals only.
    """
    if action is not Action.APPROVE:
        return
    if submitted_by is not None and submitted_by == actor_id:
        raise SelfApprovalDenied("submitter")
    if current is Status.CORRECTED and last_changed_by is not None and last_changed_by == actor_id:
        raise SelfApprovalDenied("corrector")


def submit_problems(values: dict[str, Any]) -> list[str]:
    """Minimal completeness rule (which fields are mandatory is an open business question)."""
    if all(values.get(f) is None for f in MEASUREMENT_FIELDS):
        return ["Enter at least one MW value before submitting"]
    return []
