"""D-05: the configurable delegation matrix in the pure user-administration rules."""

import pytest

from app.features.users import rules as r

OP, VW, PA, SA = r.PBS_OPERATOR, r.PBS_REPORT_VIEWER, r.PBS_ADMIN, r.SUPER_ADMIN


def admin(*pairs: tuple[str, str], uid: int = 2) -> r.Actor:
    return r.Actor(uid, frozenset({PA}), 10, frozenset(pairs))


def target(role: str = OP, uid: int = 20, active: bool = True) -> r.Target:
    return r.Target(uid, frozenset({role}), 10, active)


def update(actor: r.Actor, t: r.Target, **kw: object) -> r.Problem | None:
    args: dict[str, object] = dict(
        new_role=None,
        new_pbs_id=None,
        pbs_given=False,
        new_is_active=None,
        other_active_super_admins=1,
    )
    args.update(kw)
    return r.update_problem(actor, t, **args)  # type: ignore[arg-type]


def test_the_matrix_has_ten_pairs_and_never_names_an_admin_role():
    assert len(r.ALL_DELEGATION) == 10 and r.DEFAULT_DELEGATION == r.ALL_DELEGATION
    assert {role for role, _ in r.ALL_DELEGATION} == {OP, VW}
    assert {a for _, a in r.ALL_DELEGATION} == {
        "CREATE",
        "EDIT",
        "DEACTIVATE",
        "RESET_PASSWORD",
        "UNLOCK",
    }


def test_may_follows_the_matrix_for_a_pbs_admin_only():
    d = frozenset({(OP, r.CREATE)})
    assert (
        r.may({PA}, d, OP, r.CREATE)
        and not r.may({PA}, d, OP, r.EDIT)
        and not r.may({PA}, d, VW, r.CREATE)
    )
    assert r.may({SA}, frozenset(), PA, r.RESET_PASSWORD) and r.may({SA}, frozenset(), SA, r.CREATE)
    assert not r.may({SA}, frozenset(), "MADE_UP", r.CREATE)
    assert not r.may({OP}, r.ALL_DELEGATION, OP, r.CREATE) and not r.may(
        {VW}, r.ALL_DELEGATION, VW, r.EDIT
    )


def test_admin_roles_can_never_be_delegated_even_if_a_matrix_somehow_named_them():
    forged = r.ALL_DELEGATION | {(PA, r.CREATE), (SA, r.EDIT), (PA, r.RESET_PASSWORD)}
    assert not r.may({PA}, forged, PA, r.CREATE) and not r.may({PA}, forged, SA, r.EDIT)
    assert r.manageable_roles({PA}, forged) == {OP, VW}


def test_creating_needs_create_on_that_role():
    a = admin((OP, r.CREATE))
    assert r.creation_problem(a, OP, 10, "n@example.test", "N") is None
    assert r.creation_problem(a, VW, 10, "n@example.test", "N")[0] == "forbidden"  # type: ignore[index]
    assert r.creation_problem(admin(), OP, 10, "n@example.test", "N")[0] == "forbidden"  # type: ignore[index]


@pytest.mark.parametrize(
    "change,needs",
    [
        ({"name_changes": True}, r.EDIT),
        ({}, r.EDIT),  # an empty change still needs EDIT
        ({"new_is_active": False}, r.DEACTIVATE),
    ],
)
def test_each_change_needs_its_own_action(change: dict[str, object], needs: str):
    assert update(admin((OP, needs)), target(), **change) is None
    others = r.ALL_DELEGATION - {(OP, needs)}
    assert update(r.Actor(2, frozenset({PA}), 10, others), target(), **change)[0] == "forbidden"  # type: ignore[index]


def test_reactivating_needs_deactivate_not_edit():
    assert update(admin((OP, r.DEACTIVATE)), target(active=False), new_is_active=True) is None
    assert update(admin((OP, r.EDIT)), target(active=False), new_is_active=True)[0] == "forbidden"  # type: ignore[index]


def test_an_existing_accounts_role_never_changes_whatever_the_matrix_allows():
    # R2 (owner rule): refused even with EDIT on the old role and CREATE on the new one (the pre-R2 role-change path)
    ok = admin((OP, r.EDIT), (VW, r.CREATE))
    assert update(ok, target(OP), new_role=VW) == (
        "invalid",
        "The role of an existing account cannot be changed",
        r.ROLE_CHANGE_NOT_ALLOWED,
    )
    assert update(ok, target(OP), new_role=OP) is None  # naming the current role: no-op
    # without the authority to edit the account at all, the refusal is the authority one (403), never a hint about roles
    assert update(admin((VW, r.CREATE)), target(OP), new_role=VW)[0] == "forbidden"  # type: ignore[index]
    assert (
        update(r.Actor(2, frozenset({PA}), 10, r.ALL_DELEGATION), target(PA, uid=30), new_role=OP)[
            0
        ]
        == "forbidden"
    )  # type: ignore[index]


def test_reset_and_unlock_need_their_own_actions():
    assert r.reset_problem(admin((OP, r.RESET_PASSWORD)), target()) is None
    assert r.reset_problem(admin((OP, r.EDIT), (OP, r.UNLOCK)), target())[0] == "forbidden"  # type: ignore[index]
    assert r.manage_problem(admin((OP, r.UNLOCK)), target(), r.UNLOCK) is None
    assert r.manage_problem(admin((OP, r.RESET_PASSWORD)), target(), r.UNLOCK)[0] == "forbidden"  # type: ignore[index]


def test_the_hard_limits_hold_under_the_widest_matrix():
    full = r.Actor(2, frozenset({PA}), 10, r.ALL_DELEGATION)
    assert update(full, target(), new_pbs_id=11, pbs_given=True)[0] == "forbidden"  # no PBS moves
    assert update(full, target(PA, uid=30))[0] == "forbidden"  # never another PBS admin
    assert (
        update(full, r.Target(2, frozenset({PA}), 10, True), new_role=OP)[2]
        == r.ROLE_CHANGE_NOT_ALLOWED
    )  # type: ignore[index, misc]
    assert (
        update(full, r.Target(2, frozenset({PA}), 10, True), new_is_active=False)[0] == "forbidden"
    )
    assert r.reset_problem(full, r.Target(2, frozenset({PA}), 10, True))[0] == "forbidden"
    assert (
        r.effective_create_pbs(r.Actor(2, frozenset({PA}), 10, r.ALL_DELEGATION), 11)[1][0]
        == "forbidden"
    )  # type: ignore[index]
    boss = r.Actor(1, frozenset({SA}), None, frozenset())
    last = r.Target(5, frozenset({SA}), None, True)
    assert (
        update(boss, last, new_is_active=False, other_active_super_admins=0)[0] == "conflict"
    )  # last super admin


def test_an_empty_matrix_leaves_only_self_rename():
    nothing = admin()
    assert update(nothing, target(), name_changes=True)[0] == "forbidden"
    assert update(nothing, r.Target(2, frozenset({PA}), 10, True), name_changes=True) is None


def test_combined_changes_need_every_action_they_involve():
    deact_only = admin((OP, r.DEACTIVATE), (VW, r.CREATE))
    assert (
        update(deact_only, target(), new_is_active=False, name_changes=True)[0] == "forbidden"
    )  # renaming needs EDIT  # type: ignore[index]
    assert (
        update(deact_only, target(), new_is_active=False, new_role=VW)[2]
        == r.ROLE_CHANGE_NOT_ALLOWED
    )  # type: ignore[index, misc]
    assert (
        update(
            admin((OP, r.DEACTIVATE), (OP, r.EDIT)),
            target(),
            new_is_active=False,
            name_changes=True,
        )
        is None
    )


def test_resending_the_same_active_flag_is_not_a_deactivation():
    assert update(admin((OP, r.EDIT)), target(active=True), new_is_active=True) is None
    assert update(admin((OP, r.EDIT)), target(active=False), new_is_active=False) is None
