import pytest

from app.core.exceptions import Forbidden, NotFound
from app.core.permissions import (
    ROLE_PERMISSIONS,
    Perm,
    Principal,
    RoleName,
    Scope,
    ScopeKind,
    resolve_scope,
)


def principal(roles: set[str], pbs_id: int | None, perms: set[Perm]) -> Principal:
    return Principal(
        1,
        "u@example.test",
        pbs_id,
        frozenset(roles),
        frozenset(p.value for p in perms),
        resolve_scope(roles, pbs_id),
    )


def test_super_admin_has_every_permission() -> None:
    assert ROLE_PERMISSIONS[RoleName.SUPER_ADMIN] == frozenset(Perm)


def test_privileged_actions_are_super_admin_only() -> None:
    for perm in (
        Perm.ENTRIES_UNLOCK,
        Perm.FORECAST_PROMOTE,
        Perm.AUDIT_READ,
        Perm.FORECAST_TARGET_APPROVE,
        Perm.SCHEDULES_READ,
        Perm.SCHEDULES_MANAGE,
        Perm.ANOMALIES_CONFIGURE,
        Perm.ELIGIBILITY_CONFIGURE,
        Perm.ADMIN_DELEGATION_MANAGE,
    ):
        holders = [r for r, ps in ROLE_PERMISSIONS.items() if perm in ps]
        assert holders == [RoleName.SUPER_ADMIN], perm
    # R1 approval: these four were Super Admin only and are now shared with REB_ADMIN (and nobody else)
    for perm in (
        Perm.MASTER_DATA_MANAGE,
        Perm.FORECAST_TRAIN,
        Perm.FORECAST_TARGET_MANAGE,
        Perm.REPORT_ACCESS_MANAGE,
    ):
        holders = {r for r, ps in ROLE_PERMISSIONS.items() if perm in ps}
        assert holders == {RoleName.SUPER_ADMIN, RoleName.REB_ADMIN}, perm


def test_operator_cannot_approve_and_viewer_is_read_only() -> None:
    assert Perm.ENTRIES_APPROVE not in ROLE_PERMISSIONS[RoleName.PBS_OPERATOR]
    viewer = ROLE_PERMISSIONS[RoleName.PBS_REPORT_VIEWER]
    assert viewer and all(p.value.endswith(":read") for p in viewer)


def test_every_permission_is_granted_to_some_role() -> None:
    granted = set().union(*ROLE_PERMISSIONS.values())
    assert granted == set(Perm)


def test_scope_resolution() -> None:
    assert resolve_scope({"SUPER_ADMIN"}, None).kind is ScopeKind.ALL
    assert resolve_scope({"SUPER_ADMIN"}, 5).kind is ScopeKind.ALL
    assert resolve_scope({"PBS_OPERATOR"}, 5) == Scope(ScopeKind.PBS, 5)
    assert resolve_scope({"PBS_ADMIN"}, None).kind is ScopeKind.NONE
    assert resolve_scope(set(), 5) == Scope(ScopeKind.PBS, 5)
    assert resolve_scope({"PBS_REPORT_VIEWER", "PBS_OPERATOR"}, 7) == Scope(ScopeKind.PBS, 7)


def test_pbs_scope_blocks_cross_pbs_access() -> None:
    s = Scope(ScopeKind.PBS, 5)
    assert s.can_access_pbs(5) and not s.can_access_pbs(6)
    assert s.restrict_pbs_id(None) == 5
    assert s.restrict_pbs_id(5) == 5
    with pytest.raises(NotFound):
        s.restrict_pbs_id(6)


def test_all_scope_passes_requested_filter_through() -> None:
    s = Scope(ScopeKind.ALL)
    assert s.restrict_pbs_id(None) is None and s.restrict_pbs_id(9) == 9


def test_none_scope_is_denied() -> None:
    s = Scope(ScopeKind.NONE)
    assert not s.can_access_pbs(1)
    with pytest.raises(Forbidden):
        s.restrict_pbs_id(None)


def test_principal_require() -> None:
    p = principal({"PBS_OPERATOR"}, 1, {Perm.ENTRIES_READ})
    p.require(Perm.ENTRIES_READ)
    with pytest.raises(Forbidden):
        p.require(Perm.ENTRIES_APPROVE)


def test_ensure_visible() -> None:
    Scope(ScopeKind.ALL).ensure_visible()
    Scope(ScopeKind.PBS, 1).ensure_visible()
    with pytest.raises(Forbidden):
        Scope(ScopeKind.NONE).ensure_visible()


def test_anomaly_review_is_its_own_permission_held_by_the_two_roles_that_could_review_before() -> (
    None
):
    holders = {r for r, ps in ROLE_PERMISSIONS.items() if Perm.ANOMALIES_REVIEW in ps}
    # 0019: SUPER_ADMIN and PBS_ADMIN; 0039 adds REB_ADMIN and REB_OPERATOR (owner approval of R1)
    assert holders == {
        RoleName.SUPER_ADMIN,
        RoleName.PBS_ADMIN,
        RoleName.REB_ADMIN,
        RoleName.REB_OPERATOR,
    }
    assert Perm.ANOMALIES_REVIEW not in ROLE_PERMISSIONS[RoleName.PBS_OPERATOR]
    assert Perm.ANOMALIES_REVIEW not in ROLE_PERMISSIONS[RoleName.PBS_REPORT_VIEWER]
    assert Perm.ANOMALIES_REVIEW.value == "anomalies:review" != Perm.ENTRIES_APPROVE.value


def test_approving_entries_does_not_imply_reviewing_flags_and_back() -> None:
    # The two permissions are independent members; no role mapping derives one from the other.
    from app.core.permissions import Principal, Scope, ScopeKind

    approver = Principal(
        1,
        "a@x.test",
        1,
        frozenset({"X"}),
        frozenset({Perm.ENTRIES_APPROVE.value}),
        Scope(ScopeKind.PBS, 1),
    )
    reviewer = Principal(
        2,
        "b@x.test",
        1,
        frozenset({"X"}),
        frozenset({Perm.ANOMALIES_REVIEW.value}),
        Scope(ScopeKind.PBS, 1),
    )
    assert not approver.has(Perm.ANOMALIES_REVIEW) and reviewer.has(Perm.ANOMALIES_REVIEW)
    assert not reviewer.has(Perm.ENTRIES_APPROVE)
