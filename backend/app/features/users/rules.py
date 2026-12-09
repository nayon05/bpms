"""Who may create, change, deactivate or reset whom (PURE: no framework or database imports).

Decisions the business has not confirmed are marked PROPOSED; they are conservative and
documented in docs/business-rules.md. Every function returns a `Problem` (kind, message) or None,
so the service maps `forbidden` -> 403, `invalid` -> 422 and `conflict` -> 409 without
re-deciding anything.
"""
from __future__ import annotations

import re
import secrets
from collections.abc import Iterable
from dataclasses import dataclass

from app.core.password_policy import password_problems

SUPER_ADMIN = "SUPER_ADMIN"
PBS_ADMIN = "PBS_ADMIN"
PBS_OPERATOR = "PBS_OPERATOR"
REPORT_VIEWER = "REPORT_VIEWER"
ALL_ROLES: tuple[str, ...] = (SUPER_ADMIN, PBS_ADMIN, PBS_OPERATOR, REPORT_VIEWER)
PBS_SCOPED_ROLES: tuple[str, ...] = (PBS_ADMIN, PBS_OPERATOR, REPORT_VIEWER)

# D-05 (owner decisions 2026-12-09): what a PBS admin may do to accounts of their OWN PBS is a configurable matrix of
# (role, action) pairs, versioned by the Super Admin (migration 0032). Only these roles can ever appear in it: PBS_ADMIN and
# SUPER_ADMIN accounts are managed by a super admin only, whatever the configuration says. The hard limits below (own PBS only,
# no PBS moves, nothing on oneself, last super admin protected) are NOT configurable.
DELEGABLE_ROLES: tuple[str, ...] = (PBS_OPERATOR, REPORT_VIEWER)
CREATE, EDIT, DEACTIVATE, RESET_PASSWORD, UNLOCK = "CREATE", "EDIT", "DEACTIVATE", "RESET_PASSWORD", "UNLOCK"
DELEGATION_ACTIONS: tuple[str, ...] = (CREATE, EDIT, DEACTIVATE, RESET_PASSWORD, UNLOCK)
ALL_DELEGATION: frozenset[tuple[str, str]] = frozenset((r, a) for r in DELEGABLE_ROLES for a in DELEGATION_ACTIONS)
DEFAULT_DELEGATION = ALL_DELEGATION   # the baseline = the behaviour before D-05 (every action on operators and viewers)

Problem = tuple[str, str]          # (kind: "forbidden" | "invalid" | "conflict", message)

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass(frozen=True)
class Actor:
    user_id: int
    roles: frozenset[str]
    pbs_id: int | None
    delegation: frozenset[tuple[str, str]] = DEFAULT_DELEGATION   # D-05: the version in force (the service passes it)

    @property
    def is_super(self) -> bool:
        return SUPER_ADMIN in self.roles


@dataclass(frozen=True)
class Target:
    user_id: int
    roles: frozenset[str]
    pbs_id: int | None
    is_active: bool


def may(actor_roles: Iterable[str], delegation: frozenset[tuple[str, str]], role: str, action: str) -> bool:
    """May an actor with these roles perform `action` on an account with `role`? A super admin may do anything to any known
    role; a PBS admin only what the delegation allows, and never to a role outside DELEGABLE_ROLES; nobody else anything."""
    roles = set(actor_roles)
    if SUPER_ADMIN in roles:
        return role in ALL_ROLES
    if PBS_ADMIN in roles:
        return (role, action) in (delegation & ALL_DELEGATION)
    return False


def manageable_roles(actor_roles: Iterable[str], delegation: frozenset[tuple[str, str]] = DEFAULT_DELEGATION,
                     action: str | None = None) -> frozenset[str]:
    """Roles on which the actor may perform `action` (None = at least one action)."""
    actions = DELEGATION_ACTIONS if action is None else (action,)
    roles = set(actor_roles)
    return frozenset(r for r in ALL_ROLES if any(may(roles, delegation, r, a) for a in actions))


def valid_email(email: str) -> bool:
    e = email.strip()
    return 3 <= len(e) <= 255 and _EMAIL.match(e) is not None


def role_pbs_problem(role: str, pbs_id: int | None) -> Problem | None:
    """A PBS-scoped role needs a PBS; the super admin must not have one (it would narrow access)."""
    if role not in ALL_ROLES:
        return ("invalid", f"Unknown role {role!r}")
    if role == SUPER_ADMIN and pbs_id is not None:
        return ("invalid", "A super admin must not be tied to a PBS")
    if role != SUPER_ADMIN and pbs_id is None:
        return ("invalid", f"The role {role} requires a PBS")
    return None


def effective_create_pbs(actor: Actor, requested: int | None) -> tuple[int | None, Problem | None]:
    """Non-super actors can only create users in their own PBS (client value not trusted)."""
    if actor.is_super:
        return requested, None
    if actor.pbs_id is None:
        return None, ("forbidden", "No PBS is assigned to this account")
    if requested is not None and requested != actor.pbs_id:
        return None, ("forbidden", "You can only manage users of your own PBS")
    return actor.pbs_id, None


def creation_problem(
    actor: Actor, role: str, pbs_id: int | None, email: str, full_name: str,
) -> Problem | None:
    if not valid_email(email):
        return ("invalid", "Enter a valid email address")
    if not full_name.strip():
        return ("invalid", "Full name is required")
    if role not in ALL_ROLES:
        return ("invalid", f"Unknown role {role!r}")
    if not may(actor.roles, actor.delegation, role, CREATE):
        return ("forbidden", f"You may not create an account with the role {role}")
    return role_pbs_problem(role, pbs_id)


def can_see(actor: Actor, target_pbs_id: int | None) -> bool:
    """Super admins see everyone; others only users of their own PBS (never PBS-less accounts)."""
    if actor.is_super:
        return True
    return actor.pbs_id is not None and target_pbs_id == actor.pbs_id


_ACTION_TEXT = {EDIT: "edit", DEACTIVATE: "deactivate or reactivate", RESET_PASSWORD: "reset the password of",
                UNLOCK: "unlock", CREATE: "create"}


def manage_problem(actor: Actor, target: Target, action: str = EDIT) -> Problem | None:
    """May the actor perform `action` on this existing account? (visibility is separate: it yields 404)"""
    if not target.roles:
        return None if actor.is_super else ("forbidden", "This account has no role you may manage")
    if not all(may(actor.roles, actor.delegation, r, action) for r in target.roles):
        return ("forbidden", f"You may not {_ACTION_TEXT.get(action, action.lower())} an account with this role")
    return None


def update_problem(
    actor: Actor, target: Target, *, new_role: str | None, new_pbs_id: int | None, pbs_given: bool,
    new_is_active: bool | None, other_active_super_admins: int, name_changes: bool = False,
) -> Problem | None:
    """Everything an update must satisfy. `other_active_super_admins` excludes the target itself.
    D-05: each change needs its own delegated action: a name change (or an empty change) EDIT, an active-flag change
    DEACTIVATE, a role change EDIT on the current role AND CREATE on the new one."""
    is_self = actor.user_id == target.user_id
    role_changes = new_role is not None and {new_role} != set(target.roles)
    pbs_changes = pbs_given and new_pbs_id != target.pbs_id
    active_changes = new_is_active is not None and new_is_active != target.is_active
    if not is_self:
        needed = ([DEACTIVATE] if active_changes else []) + ([EDIT] if role_changes else [])
        if name_changes or not needed:
            needed.append(EDIT)
        for action in needed:
            blocked = manage_problem(actor, target, action)
            if blocked:
                return blocked
    if is_self and (role_changes or pbs_changes):
        return ("forbidden", "You cannot change your own role or PBS")
    if is_self and new_is_active is False:
        return ("forbidden", "You cannot deactivate your own account")
    if role_changes and not may(actor.roles, actor.delegation, str(new_role), CREATE):
        return ("forbidden", f"You may not assign the role {new_role}")
    role = new_role if new_role is not None else next(iter(target.roles), None)
    pbs_id = new_pbs_id if pbs_given else target.pbs_id
    if not actor.is_super and pbs_changes:
        return ("forbidden", "Only a super admin can move a user to another PBS")
    if role is not None:
        issue = role_pbs_problem(role, pbs_id)
        if issue:
            return issue
    removes_super = SUPER_ADMIN in target.roles and target.is_active and (
        new_is_active is False or (new_role is not None and new_role != SUPER_ADMIN))
    if removes_super and other_active_super_admins < 1:
        return ("conflict", "This is the last active super admin; the system would have none left")
    return None


def reset_problem(actor: Actor, target: Target) -> Problem | None:
    if actor.user_id == target.user_id:
        return ("forbidden", "Use the change-password option for your own account")
    return manage_problem(actor, target, RESET_PASSWORD)


def generate_temporary_password(email: str) -> str:
    """Random and policy-compliant for this email. Shown once; only its hash is stored."""
    for _ in range(20):
        candidate = secrets.token_urlsafe(18)
        if not password_problems(candidate, email):
            return candidate
    raise RuntimeError("could not generate a policy-compliant password")  # practically unreachable
