"""R1 (migration 0039): seven roles, four data scopes, Super Admin identification and reserved permissions (pure; no database)."""

import pytest

from app.core.exceptions import Forbidden, Invalid, NotFound
from app.core.permissions import (
    PBS_ROLES,
    READ_ONLY_PERMISSIONS,
    REB_ROLES,
    ROLE_PERMISSIONS,
    SUPER_ADMIN_RESERVED,
    Perm,
    Principal,
    RoleName,
    ScopeKind,
    effective_permissions,
    resolve_scope,
)
from app.features.users import rules

BREB = 1
ALL_PERMS = frozenset(p.value for p in Perm)
RESERVED = frozenset(p.value for p in SUPER_ADMIN_RESERVED)


def principal(
    role: str,
    pbs: int | None,
    org: int | None,
    perms: frozenset[str] | None = None,
    granted: frozenset[int] = frozenset(),
) -> Principal:
    roles = frozenset({role})
    raw = (
        perms if perms is not None else frozenset(p.value for p in ROLE_PERMISSIONS[RoleName(role)])
    )
    return Principal(
        1,
        "x@example.test",
        pbs,
        roles,
        effective_permissions(roles, raw),
        resolve_scope(roles, pbs, granted, raw, org),
        organization_id=org,
    )


# ------------------------------------------------------------------------------------------------ roles and the matrix


def test_there_are_exactly_seven_roles_in_three_groups():
    assert {r.value for r in RoleName} == {
        "SUPER_ADMIN",
        "REB_ADMIN",
        "REB_OPERATOR",
        "REB_REPORT_VIEWER",
        "PBS_ADMIN",
        "PBS_OPERATOR",
        "PBS_REPORT_VIEWER",
    }
    assert REB_ROLES == {"REB_ADMIN", "REB_OPERATOR", "REB_REPORT_VIEWER"}
    assert PBS_ROLES == {"PBS_ADMIN", "PBS_OPERATOR", "PBS_REPORT_VIEWER"}
    assert set(ROLE_PERMISSIONS) == set(RoleName)


def test_the_reb_roles_hold_exactly_the_owner_approved_matrix():
    # Owner approval of R1 (2026-12-10), sections 2-5. Exact sets: nothing beyond the decisions.
    m = {r.value: {p.value for p in ps} for r, ps in ROLE_PERMISSIONS.items()}
    assert m["REB_ADMIN"] == {
        "users:read",
        "users:manage",
        "master_data:read",
        "master_data:manage",
        "entries:read",
        "entries:approve",
        "entries:correct",
        "entries:lock",
        "reports:read",
        "forecast:read",
        "forecast:zone_read",
        "forecast:grid_read",  # GF-7 (owner, 2026-12-11)
        "forecast:train",
        "forecast:target_manage",
        "anomalies:review",
        "report_access:manage",
    }
    assert not m["REB_ADMIN"] & {
        "entries:write",
        "entries:submit",
        "entries:unlock",
        "forecast:promote",
        "forecast:target_approve",
        "anomalies:configure",
        "eligibility:configure",
        "schedules:read",
        "schedules:manage",
        "admin_delegation:manage",
        "audit:read",
    }
    assert m["REB_OPERATOR"] == {
        "master_data:read",
        "entries:read",
        "entries:write",  # R1 amendment 0042 (owner, 2026-12-11)
        "entries:submit",  # R1 amendment 0042 (owner, 2026-12-11)
        "reports:read",
        "forecast:read",
        "forecast:zone_read",
        "forecast:grid_read",  # GF-7 (owner, 2026-12-11)
        "anomalies:review",
    }
    assert m["REB_REPORT_VIEWER"] == {
        "master_data:read",
        "reports:read",
        "forecast:read",
        "forecast:zone_read",
        "forecast:grid_read",  # GF-7 (owner, 2026-12-11)
    }
    assert m["PBS_REPORT_VIEWER"] == {
        "master_data:read",
        "entries:read",
        "reports:read",
        "forecast:read",
    }
    assert "forecast:zone_read" not in m["PBS_REPORT_VIEWER"] | m["PBS_ADMIN"] | m["PBS_OPERATOR"]
    assert "forecast:zone_read" in m["SUPER_ADMIN"]
    assert "forecast:grid_read" not in m["PBS_REPORT_VIEWER"] | m["PBS_ADMIN"] | m["PBS_OPERATOR"]
    assert "forecast:grid_read" in m["SUPER_ADMIN"]


def test_no_role_but_super_admin_is_seeded_with_a_reserved_permission():
    for role, perms in ROLE_PERMISSIONS.items():
        held = {p.value for p in perms} & RESERVED
        assert held == (RESERVED if role is RoleName.SUPER_ADMIN else set()), role


def test_the_reserved_set_is_the_owner_approved_list():
    assert RESERVED == {
        "audit:read",
        "forecast:promote",
        "forecast:target_approve",
        "entries:unlock",
        "schedules:read",
        "schedules:manage",
        "anomalies:configure",
        "eligibility:configure",
        "admin_delegation:manage",
    }
    assert not RESERVED & READ_ONLY_PERMISSIONS


# ------------------------------------------------------------------------------------------------ data scope per role


@pytest.mark.parametrize(
    ("role", "pbs", "org", "kind"),
    [
        ("SUPER_ADMIN", None, None, ScopeKind.ALL),
        ("REB_ADMIN", None, BREB, ScopeKind.ALL),
        ("REB_OPERATOR", None, BREB, ScopeKind.ALL),
        ("REB_REPORT_VIEWER", None, BREB, ScopeKind.GRANTED),
        ("PBS_ADMIN", 5, None, ScopeKind.PBS),
        ("PBS_OPERATOR", 5, None, ScopeKind.PBS),
        ("PBS_REPORT_VIEWER", 5, None, ScopeKind.PBS),
    ],
)
def test_each_role_gets_its_scope(role: str, pbs: int | None, org: int | None, kind: ScopeKind):
    p = principal(role, pbs, org)
    assert p.scope.kind is kind
    if kind is ScopeKind.PBS:
        assert p.scope.readable_pbs_ids == {5} and p.scope.restrict_pbs_id(None) == 5
        with pytest.raises(NotFound):
            p.scope.restrict_pbs_id(6)


@pytest.mark.parametrize(
    ("role", "pbs", "org"),
    [
        ("REB_ADMIN", 5, BREB),
        ("REB_ADMIN", None, None),
        ("REB_OPERATOR", 5, None),
        ("REB_REPORT_VIEWER", 5, BREB),
        ("PBS_ADMIN", None, None),
        ("PBS_ADMIN", 5, BREB),
        ("PBS_OPERATOR", None, BREB),
        ("PBS_REPORT_VIEWER", 5, BREB),
    ],
)
def test_an_inconsistent_role_organization_pbs_combination_gets_no_data(
    role: str, pbs: int | None, org: int | None
):
    # The database refuses these at commit; the application still fails closed if one ever appears.
    s = resolve_scope(
        {role}, pbs, (), frozenset(p.value for p in ROLE_PERMISSIONS[RoleName(role)]), org
    )
    assert s.kind is ScopeKind.NONE and s.readable_pbs_ids == frozenset()


def test_a_reb_role_combined_with_another_role_gets_no_data():
    assert resolve_scope({"REB_ADMIN", "PBS_ADMIN"}, None, (), (), BREB).kind is ScopeKind.NONE
    assert resolve_scope({"REB_OPERATOR", "REB_ADMIN"}, None, (), (), BREB).kind is ScopeKind.NONE


def test_organization_membership_alone_grants_no_scope_and_no_permission():
    s = resolve_scope(set(), None, (), (), BREB)
    assert s.kind is ScopeKind.NONE
    s = resolve_scope({"PBS_ADMIN"}, None, (), (), BREB)  # a PBS role "moved" to BREB without a PBS
    assert s.kind is ScopeKind.NONE
    p = Principal(
        1,
        "x@example.test",
        None,
        frozenset(),
        frozenset(),
        resolve_scope(set(), None, (), (), BREB),
        organization_id=BREB,
    )
    assert not any(p.has(perm) for perm in Perm)


def test_a_granted_user_must_name_a_pbs_for_per_pbs_views():
    p = principal("REB_REPORT_VIEWER", None, BREB, granted=frozenset({3}))
    with pytest.raises(Invalid):
        p.scope.restrict_pbs_id(None)
    assert p.scope.restrict_pbs_id(3) == 3


# ------------------------------------------------------------------------------------------------ Super Admin identification


def test_only_the_super_admin_role_makes_a_super_admin():
    assert principal("SUPER_ADMIN", None, None).is_super_admin
    for role, pbs, org in (
        ("REB_ADMIN", None, BREB),
        ("REB_OPERATOR", None, BREB),
        ("REB_REPORT_VIEWER", None, BREB),
        ("PBS_ADMIN", 5, None),
        ("PBS_OPERATOR", 5, None),
        ("PBS_REPORT_VIEWER", 5, None),
    ):
        p = principal(role, pbs, org)
        assert not p.is_super_admin
        with pytest.raises(Forbidden):
            p.require_super_admin()


def test_all_scope_does_not_imply_super_admin():
    reb_admin = principal("REB_ADMIN", None, BREB)
    assert reb_admin.scope.kind is ScopeKind.ALL and not reb_admin.is_super_admin


# ------------------------------------------------------------------------------------------------ reserved permissions (layer 1)


@pytest.mark.parametrize(
    ("role", "pbs", "org"),
    [
        ("REB_ADMIN", None, BREB),
        ("REB_OPERATOR", None, BREB),
        ("PBS_ADMIN", 5, None),
        ("PBS_OPERATOR", 5, None),
        ("PBS_REPORT_VIEWER", 5, None),
        ("CUSTOM_ROLE", 5, None),
    ],
)
def test_a_reserved_permission_never_works_for_a_non_super_account_even_if_seeded(
    role: str, pbs: int | None, org: int | None
):
    roles = frozenset({role})
    raw = ALL_PERMS  # a mis-seeded role holding everything
    p = Principal(
        1,
        "x@example.test",
        pbs,
        roles,
        effective_permissions(roles, raw),
        resolve_scope(roles, pbs, (), raw, org),
        organization_id=org,
    )
    assert not p.permissions & RESERVED  # removed when the principal is built
    for perm in SUPER_ADMIN_RESERVED:
        assert not p.has(perm)
        with pytest.raises(Forbidden):
            p.require(perm)
    # even a hand-built principal that kept them cannot use them (has() checks the role too)
    hand = Principal(
        1,
        "x@example.test",
        pbs,
        roles,
        raw,
        resolve_scope(roles, pbs, (), raw, org),
        organization_id=org,
    )
    assert not any(hand.has(perm) for perm in SUPER_ADMIN_RESERVED)
    assert hand.has(Perm.REPORTS_READ)  # ordinary permissions are unaffected


def test_a_super_admin_keeps_every_permission():
    p = principal("SUPER_ADMIN", None, None)
    assert p.permissions == ALL_PERMS
    assert all(p.has(perm) for perm in Perm)


# ------------------------------------------------------------------------------------------------ role / organization / PBS rule


@pytest.mark.parametrize(
    ("role", "org", "pbs", "ok"),
    [
        ("SUPER_ADMIN", None, None, True),
        ("SUPER_ADMIN", BREB, None, False),
        ("SUPER_ADMIN", None, 5, False),
        ("REB_ADMIN", BREB, None, True),
        ("REB_ADMIN", None, None, False),
        ("REB_ADMIN", BREB, 5, False),
        ("REB_OPERATOR", BREB, None, True),
        ("REB_OPERATOR", None, 5, False),
        ("REB_REPORT_VIEWER", BREB, None, True),
        ("REB_REPORT_VIEWER", BREB, 5, False),
        ("PBS_ADMIN", None, 5, True),
        ("PBS_ADMIN", BREB, 5, False),
        ("PBS_ADMIN", None, None, False),
        ("PBS_OPERATOR", None, 5, True),
        ("PBS_OPERATOR", BREB, None, False),
        ("PBS_REPORT_VIEWER", None, 5, True),
        ("PBS_REPORT_VIEWER", BREB, 5, False),
    ],
)
def test_the_affiliation_rule_mirrors_the_database(
    role: str, org: int | None, pbs: int | None, ok: bool
):
    assert (rules.affiliation_problem(role, org, pbs) is None) is ok


def test_the_user_api_assigns_all_seven_roles_to_new_accounts_from_r2():
    assert rules.ALL_ROLES == (
        "SUPER_ADMIN",
        "REB_ADMIN",
        "REB_OPERATOR",
        "REB_REPORT_VIEWER",
        "PBS_ADMIN",
        "PBS_OPERATOR",
        "PBS_REPORT_VIEWER",
    )
    for role in ("REB_ADMIN", "REB_OPERATOR", "REB_REPORT_VIEWER"):
        assert rules.role_pbs_problem(role, None) is None  # BREB is assigned by the server
        assert rules.role_pbs_problem(role, 5)[2] == rules.AFFILIATION_INVALID  # type: ignore[index, misc]
        assert rules.organization_for(role, 42) == 42
    for role in ("SUPER_ADMIN", "PBS_ADMIN", "PBS_OPERATOR", "PBS_REPORT_VIEWER"):
        assert rules.organization_for(role, 42) is None
