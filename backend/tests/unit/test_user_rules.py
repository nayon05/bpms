"""Who may create, change, deactivate or reset whom (pure rules; privilege-escalation surface)."""
import pytest

from app.core.password_policy import password_problems
from app.features.users import rules as r

SUPER = r.Actor(1, frozenset({r.SUPER_ADMIN}), None)
ADMIN_P1 = r.Actor(2, frozenset({r.PBS_ADMIN}), 10)
OPERATOR_P1 = r.Actor(3, frozenset({r.PBS_OPERATOR}), 10)


def tgt(uid=50, role=r.PBS_OPERATOR, pbs=10, active=True, roles=None):
    return r.Target(uid, frozenset(roles if roles is not None else {role}), pbs, active)


def upd(actor, target, **kw):
    args = {"new_role": None, "new_pbs_id": None, "pbs_given": False, "new_is_active": None,
            "other_active_super_admins": 1}
    args.update(kw)
    return r.update_problem(actor, target, **args)


def kind(problem):
    return None if problem is None else problem[0]


def code(problem):
    return None if problem is None or len(problem) < 3 else problem[2]


REB = r.Actor(4, frozenset({r.REB_ADMIN}), None)


# ------------------------------------------------------------------ roles a person may hand out

def test_manageable_roles():
    assert r.manageable_roles({r.SUPER_ADMIN}) == frozenset(r.ALL_ROLES)
    assert r.manageable_roles({r.PBS_ADMIN}) == {r.PBS_OPERATOR, r.PBS_REPORT_VIEWER}
    assert r.manageable_roles({r.PBS_OPERATOR}) == frozenset()
    assert r.manageable_roles({r.PBS_REPORT_VIEWER}) == frozenset()
    assert r.manageable_roles(set()) == frozenset()
    assert r.manageable_roles({"MADE_UP"}) == frozenset()
    # the highest role wins
    assert r.manageable_roles({r.PBS_OPERATOR, r.SUPER_ADMIN}) == frozenset(r.ALL_ROLES)


def test_a_pbs_admin_can_never_hand_out_admin_or_super_admin():
    assert r.PBS_ADMIN not in r.manageable_roles({r.PBS_ADMIN})
    assert r.SUPER_ADMIN not in r.manageable_roles({r.PBS_ADMIN})


# ------------------------------------------------------------------ role / PBS consistency

@pytest.mark.parametrize("role,pbs,expected", [
    (r.SUPER_ADMIN, None, None), (r.PBS_ADMIN, 5, None), (r.PBS_OPERATOR, 5, None),
    (r.PBS_REPORT_VIEWER, 5, None), (r.SUPER_ADMIN, 5, "invalid"), (r.PBS_ADMIN, None, "invalid"),
    (r.PBS_OPERATOR, None, "invalid"),
    (r.PBS_REPORT_VIEWER, None, "invalid"), ("ROOT", 5, "invalid"), ("", None, "invalid"),
])
def test_role_and_pbs_must_agree(role, pbs, expected):
    assert kind(r.role_pbs_problem(role, pbs)) == expected


# ------------------------------------------------------------------ create

def test_a_super_admin_chooses_the_pbs_everyone_else_gets_their_own():
    assert r.effective_create_pbs(SUPER, 7) == (7, None)
    assert r.effective_create_pbs(SUPER, None) == (None, None)
    assert r.effective_create_pbs(ADMIN_P1, None) == (10, None)
    assert r.effective_create_pbs(ADMIN_P1, 10) == (10, None)


def test_a_client_supplied_pbs_for_someone_elses_pbs_is_refused():
    pbs, problem = r.effective_create_pbs(ADMIN_P1, 99)
    assert pbs is None and kind(problem) == "forbidden"
    no_pbs_admin = r.Actor(9, frozenset({r.PBS_ADMIN}), None)
    assert kind(r.effective_create_pbs(no_pbs_admin, None)[1]) == "forbidden"


def test_creation_rules():
    assert r.creation_problem(SUPER, r.PBS_ADMIN, 10, "a@b.co", "Ann") is None
    assert r.creation_problem(SUPER, r.SUPER_ADMIN, None, "a@b.co", "Ann") is None
    assert r.creation_problem(ADMIN_P1, r.PBS_OPERATOR, 10, "a@b.co", "Ann") is None
    assert r.creation_problem(ADMIN_P1, r.PBS_REPORT_VIEWER, 10, "a@b.co", "Ann") is None
    for role in (r.PBS_ADMIN, r.SUPER_ADMIN):
        assert kind(r.creation_problem(ADMIN_P1, role, 10, "a@b.co", "Ann")) == "forbidden"
    problem = r.creation_problem(OPERATOR_P1, r.PBS_REPORT_VIEWER, 10, "a@b.co", "Ann")
    assert kind(problem) == "forbidden"
    assert kind(r.creation_problem(SUPER, "ROOT", None, "a@b.co", "Ann")) == "invalid"
    assert kind(r.creation_problem(SUPER, r.PBS_OPERATOR, None, "a@b.co", "Ann")) == "invalid"
    assert kind(r.creation_problem(SUPER, r.PBS_OPERATOR, 10, "not-an-email", "Ann")) == "invalid"
    assert kind(r.creation_problem(SUPER, r.PBS_OPERATOR, 10, "a@b.co", "   ")) == "invalid"


@pytest.mark.parametrize("email,ok", [
    ("a@b.co", True), ("first.last@sub.example.org", True), ("a@b", False), ("@b.co", False),
    ("a b@c.co", False),
    ("a@b.co ", True), ("", False), ("x" * 251 + "@b.co", False), ("x" * 250 + "@b.co", True),
])
def test_email_shape(email, ok):
    assert r.valid_email(email) is ok


def test_visibility_is_confined_to_the_actors_pbs():
    assert r.can_see(SUPER, None) and r.can_see(SUPER, 99)
    assert r.can_see(ADMIN_P1, 10)
    assert not r.can_see(ADMIN_P1, 11)
    # PBS-less accounts (super admins) are invisible to a PBS admin
    assert not r.can_see(ADMIN_P1, None)
    assert not r.can_see(r.Actor(9, frozenset({r.PBS_ADMIN}), None), None)


# ------------------------------------------------------------------ update

def test_a_pbs_admin_manages_operators_and_viewers_but_not_admins():
    assert upd(ADMIN_P1, tgt(role=r.PBS_OPERATOR), new_is_active=False) is None
    assert upd(ADMIN_P1, tgt(role=r.PBS_REPORT_VIEWER), new_role=r.PBS_OPERATOR) is None
    assert kind(upd(ADMIN_P1, tgt(role=r.PBS_ADMIN), new_is_active=False)) == "forbidden"
    super_target = tgt(role=r.SUPER_ADMIN, pbs=None)
    assert kind(upd(ADMIN_P1, super_target, new_is_active=False)) == "forbidden"


def test_a_pbs_admin_cannot_promote_anyone_to_admin_or_super_admin():
    for role in (r.PBS_ADMIN, r.SUPER_ADMIN):
        assert kind(upd(ADMIN_P1, tgt(role=r.PBS_OPERATOR), new_role=role)) == "forbidden"


def test_a_target_holding_any_unmanageable_role_cannot_be_managed():
    mixed = tgt(roles={r.PBS_OPERATOR, r.PBS_ADMIN})
    assert kind(upd(ADMIN_P1, mixed, new_is_active=False)) == "forbidden"
    assert upd(SUPER, mixed, new_is_active=False) is None


def test_a_target_with_no_role_is_only_manageable_by_a_super_admin():
    orphan = tgt(roles=set())
    assert upd(SUPER, orphan, new_is_active=False) is None
    assert kind(upd(ADMIN_P1, orphan, new_is_active=False)) == "forbidden"


def test_nobody_can_change_their_own_role_pbs_or_active_state():
    me = tgt(uid=SUPER.user_id, role=r.SUPER_ADMIN, pbs=None)
    assert kind(upd(SUPER, me, new_role=r.PBS_ADMIN, new_pbs_id=3, pbs_given=True)) == "forbidden"
    assert kind(upd(SUPER, me, new_is_active=False)) == "forbidden"
    actor = r.Actor(60, frozenset({r.SUPER_ADMIN}), None)
    # whatever the data says, the actor is protected from themselves
    mine = tgt(uid=60, role=r.PBS_OPERATOR)
    assert kind(upd(actor, mine, new_pbs_id=11, pbs_given=True)) == "forbidden"


def test_changing_only_ones_own_name_is_not_blocked():
    me = tgt(uid=SUPER.user_id, role=r.SUPER_ADMIN, pbs=None)
    assert upd(SUPER, me) is None
    # restating the same values is a no-op, not a change
    assert upd(SUPER, me, new_role=r.SUPER_ADMIN, new_pbs_id=None, pbs_given=True) is None


def test_the_last_active_super_admin_cannot_be_removed():
    other = tgt(uid=60, role=r.SUPER_ADMIN, pbs=None)
    assert kind(upd(SUPER, other, new_is_active=False, other_active_super_admins=0)) == "conflict"
    demote = {"new_role": r.PBS_ADMIN, "new_pbs_id": 3, "pbs_given": True}
    assert kind(upd(SUPER, other, other_active_super_admins=0, **demote)) == "conflict"
    assert upd(SUPER, other, new_is_active=False, other_active_super_admins=1) is None
    assert upd(SUPER, other, other_active_super_admins=1, **demote) is None


def test_deactivating_an_already_inactive_super_admin_does_not_trip_the_last_admin_guard():
    gone = tgt(uid=60, role=r.SUPER_ADMIN, pbs=None, active=False)
    assert upd(SUPER, gone, new_is_active=False, other_active_super_admins=0) is None
    assert upd(SUPER, gone, new_is_active=True, other_active_super_admins=0) is None


def test_only_a_super_admin_can_move_a_user_to_another_pbs():
    assert upd(SUPER, tgt(), new_pbs_id=11, pbs_given=True) is None
    assert kind(upd(ADMIN_P1, tgt(), new_pbs_id=11, pbs_given=True)) == "forbidden"
    # restating the same PBS is not a move
    assert upd(ADMIN_P1, tgt(), new_pbs_id=10, pbs_given=True) is None


def test_role_changes_r2_super_and_pbs_admin_keep_them_reb_admin_never():
    # super admin: any role change that stays on the same side of BREB / PBS-or-none (pre-R2 authority, owner 2026-12-10)
    assert upd(SUPER, tgt(), new_role=r.PBS_ADMIN) is None
    assert upd(SUPER, tgt(), new_role=r.SUPER_ADMIN, new_pbs_id=None, pbs_given=True) is None
    assert upd(SUPER, tgt(role=r.SUPER_ADMIN, pbs=None), new_role=r.PBS_OPERATOR, new_pbs_id=10, pbs_given=True,
               other_active_super_admins=1) is None
    assert upd(SUPER, tgt(role=r.REB_OPERATOR, pbs=None), new_role=r.REB_REPORT_VIEWER) is None
    assert upd(SUPER, tgt(role=r.REB_REPORT_VIEWER, pbs=None), new_role=r.REB_ADMIN) is None
    # ... but never across BREB <-> PBS / no organization (not part of R2)
    for target, new in ((tgt(), r.REB_OPERATOR), (tgt(role=r.REB_OPERATOR, pbs=None), r.PBS_OPERATOR),
                        (tgt(role=r.SUPER_ADMIN, pbs=None), r.REB_ADMIN), (tgt(role=r.REB_ADMIN, pbs=None), r.SUPER_ADMIN)):
        for extra in ({}, {"new_pbs_id": None, "pbs_given": True}, {"new_pbs_id": 10, "pbs_given": True}):
            problem = upd(SUPER, target, new_role=new, other_active_super_admins=1, **extra)
            assert problem is not None and code(problem) == r.ROLE_CHANGE_NOT_ALLOWED, (target, new, extra, problem)
    # PBS admin: operator <-> viewer under D-05, never to or from an admin role (regression)
    assert upd(ADMIN_P1, tgt(), new_role=r.PBS_REPORT_VIEWER) is None
    assert upd(ADMIN_P1, tgt(role=r.PBS_REPORT_VIEWER), new_role=r.PBS_OPERATOR) is None
    assert kind(upd(ADMIN_P1, tgt(), new_role=r.PBS_ADMIN)) == "forbidden"
    assert kind(upd(ADMIN_P1, tgt(), new_role=r.REB_OPERATOR)) == "forbidden"
    # REB admin: never, on any account it manages, whatever comes with it
    for role in r.REB_ADMIN_MANAGEABLE:
        target = tgt(role=role, pbs=10 if role in r.PBS_SCOPED_ROLES else None)
        for new in r.ALL_ROLES:
            if new == role:
                continue
            for extra in ({}, {"name_changes": True}, {"new_is_active": False}):
                problem = upd(REB, target, new_role=new, other_active_super_admins=1, **extra)
                assert problem is not None and problem[0] == "forbidden" and code(problem) == r.ROLE_CHANGE_NOT_ALLOWED, (role, new)
        assert upd(REB, target, new_role=role, name_changes=True) is None                    # naming the current role: no-op
    # PBS affiliation
    assert code(upd(SUPER, tgt(), new_pbs_id=None, pbs_given=True)) == r.AFFILIATION_INVALID
    assert code(upd(SUPER, tgt(role=r.REB_OPERATOR, pbs=None), new_pbs_id=10, pbs_given=True)) == r.AFFILIATION_INVALID
    assert upd(SUPER, tgt(), new_pbs_id=11, pbs_given=True) is None                     # only a super admin moves a PBS account
    assert kind(upd(REB, tgt(), new_pbs_id=11, pbs_given=True)) == "forbidden"
    assert kind(upd(ADMIN_P1, tgt(), new_pbs_id=11, pbs_given=True)) == "forbidden"


# ------------------------------------------------------------------ reset

def test_password_reset_rules():
    assert r.reset_problem(ADMIN_P1, tgt(role=r.PBS_OPERATOR)) is None
    assert r.reset_problem(SUPER, tgt(role=r.PBS_ADMIN)) is None
    assert kind(r.reset_problem(ADMIN_P1, tgt(role=r.PBS_ADMIN))) == "forbidden"
    me = tgt(uid=SUPER.user_id, role=r.SUPER_ADMIN, pbs=None)
    assert kind(r.reset_problem(SUPER, me)) == "forbidden"


def test_temporary_passwords_satisfy_the_policy_for_awkward_emails_and_differ():
    emails = ["a@b.co", "very.long.name.indeed@example.org", "aaaa@x.co", "x" * 60 + "@y.co"]
    seen = set()
    for email in emails * 5:
        pw = r.generate_temporary_password(email)
        assert password_problems(pw, email) == []
        seen.add(pw)
    assert len(seen) == len(emails) * 5


def test_anyone_may_change_only_their_own_name_even_a_pbs_admin():
    me = tgt(uid=ADMIN_P1.user_id, role=r.PBS_ADMIN, pbs=10)
    assert upd(ADMIN_P1, me) is None                                       # nothing but a name
    # restating the same role / PBS is a no-op, not an escalation attempt
    assert upd(ADMIN_P1, me, new_role=r.PBS_ADMIN, new_pbs_id=10, pbs_given=True) is None
    # but a real change is still refused
    assert kind(upd(ADMIN_P1, me, new_role=r.PBS_OPERATOR)) == "forbidden"
    assert kind(upd(ADMIN_P1, me, new_is_active=False)) == "forbidden"


def test_restating_a_target_role_the_actor_cannot_assign_is_not_an_escalation():
    admin_target = tgt(uid=70, role=r.PBS_ADMIN, pbs=10)
    # a PBS admin still cannot touch another admin at all
    assert kind(upd(ADMIN_P1, admin_target, new_role=r.PBS_ADMIN)) == "forbidden"
    # a super admin restating an admin's role changes nothing and is allowed
    assert upd(SUPER, admin_target, new_role=r.PBS_ADMIN) is None


# ------------------------------------------------------------------ R2: the complete authority table (actor x target role x action)
_ACTOR_ROLES = (r.SUPER_ADMIN, r.REB_ADMIN, r.REB_OPERATOR, r.REB_REPORT_VIEWER, r.PBS_ADMIN, r.PBS_OPERATOR, r.PBS_REPORT_VIEWER,
                "CUSTOM_ROLE")
_EXPECTED = {
    r.SUPER_ADMIN: set(r.ALL_ROLES),
    r.REB_ADMIN: {r.PBS_ADMIN, r.PBS_OPERATOR, r.PBS_REPORT_VIEWER, r.REB_OPERATOR, r.REB_REPORT_VIEWER},
    r.PBS_ADMIN: {r.PBS_OPERATOR, r.PBS_REPORT_VIEWER},          # the D-05 baseline (all pairs), own PBS only
}


def _actor_of(role: str) -> r.Actor:
    pbs = 10 if role in r.PBS_SCOPED_ROLES or role == "CUSTOM_ROLE" else None
    return r.Actor(7, frozenset({role}), pbs, r.ALL_DELEGATION)


def _target_of(role: str, uid: int = 50) -> r.Target:
    return r.Target(uid, frozenset({role}), 10 if role in r.PBS_SCOPED_ROLES else None, True)


@pytest.mark.parametrize("actor_role", _ACTOR_ROLES)
@pytest.mark.parametrize("target_role", r.ALL_ROLES)
@pytest.mark.parametrize("action", r.DELEGATION_ACTIONS)
def test_who_may_do_what_to_whom(actor_role: str, target_role: str, action: str) -> None:
    allowed = target_role in _EXPECTED.get(actor_role, set())
    assert r.may({actor_role}, r.ALL_DELEGATION, target_role, action) is allowed
    actor, target = _actor_of(actor_role), _target_of(target_role)
    if action == r.CREATE:
        pbs = 10 if target_role in r.PBS_SCOPED_ROLES else None
        problem = r.creation_problem(actor, target_role, pbs, "n@example.test", "N")
    elif action == r.EDIT:
        problem = upd(actor, target, name_changes=True)
    elif action == r.DEACTIVATE:
        problem = upd(actor, target, new_is_active=False, other_active_super_admins=1)
    elif action == r.RESET_PASSWORD:
        problem = r.reset_problem(actor, target)
    else:
        problem = r.unlock_problem(actor, target)
    if allowed:
        assert problem is None, problem
    else:
        assert problem is not None and problem[0] == "forbidden" and code(problem) == r.ROLE_NOT_MANAGEABLE, problem


def test_the_manageable_roles_are_exactly_the_approved_ones() -> None:
    assert r.REB_ADMIN_MANAGEABLE == (r.PBS_ADMIN, r.PBS_OPERATOR, r.PBS_REPORT_VIEWER, r.REB_OPERATOR, r.REB_REPORT_VIEWER)
    assert r.manageable_roles({r.REB_ADMIN}) == frozenset(r.REB_ADMIN_MANAGEABLE)
    assert not r.manageable_roles({r.REB_OPERATOR}) and not r.manageable_roles({r.REB_REPORT_VIEWER})
    # fixed, not configurable: no delegation version can widen or narrow a REB admin
    assert r.manageable_roles({r.REB_ADMIN}, frozenset()) == frozenset(r.REB_ADMIN_MANAGEABLE)


@pytest.mark.parametrize("change", [{"name_changes": True}, {"new_is_active": False}, {"new_is_active": True},
                                    {"new_role": r.REB_ADMIN}, {"new_role": r.REB_OPERATOR}, {}])
def test_a_reb_admin_can_change_nothing_on_its_own_account(change: dict[str, object]) -> None:
    me = r.Target(REB.user_id, frozenset({r.REB_ADMIN}), None, True)
    assert code(upd(REB, me, **change)) == r.ROLE_NOT_MANAGEABLE                   # type: ignore[arg-type]
    assert r.reset_problem(REB, me)[0] == "forbidden"                             # type: ignore[index]
    assert code(r.unlock_problem(REB, me)) == r.ROLE_NOT_MANAGEABLE


def test_a_reb_admin_names_any_pbs_for_a_pbs_account_and_none_for_a_reb_account() -> None:
    assert r.effective_create_pbs(REB, 11) == (11, None)
    assert r.effective_create_pbs(REB, None) == (None, None)
    assert r.creation_problem(REB, r.PBS_OPERATOR, 11, "n@example.test", "N") is None
    assert code(r.creation_problem(REB, r.PBS_OPERATOR, None, "n@example.test", "N")) == r.AFFILIATION_INVALID
    assert r.creation_problem(REB, r.REB_OPERATOR, None, "n@example.test", "N") is None
    assert code(r.creation_problem(REB, r.REB_OPERATOR, 11, "n@example.test", "N")) == r.AFFILIATION_INVALID
    # a PBS admin is still confined to its own PBS and never creates a REB account
    assert r.effective_create_pbs(ADMIN_P1, 11)[1][0] == "forbidden"                 # type: ignore[index]
    assert code(r.creation_problem(ADMIN_P1, r.REB_OPERATOR, 10, "n@example.test", "N")) == r.ROLE_NOT_MANAGEABLE
    # PBS moves stay a super admin's (existing rule)
    assert kind(upd(REB, tgt(), new_pbs_id=11, pbs_given=True)) == "forbidden"
