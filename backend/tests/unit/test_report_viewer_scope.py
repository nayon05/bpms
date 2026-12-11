"""D-04 as amended by R1 (0039): the GRANTED scope of a REB_REPORT_VIEWER and its fail-closed invariants (pure; no database).

A REB_REPORT_VIEWER belongs to BREB, has NO PBS of its own and reads exactly the PBS granted to it now. There is no home PBS
and no default PBS; a PBS outside the grants is indistinguishable from a PBS that does not exist (404).
"""

import pytest

from app.core.exceptions import Forbidden, Invalid, NotFound
from app.core.permissions import (
    READ_ONLY_PERMISSIONS,
    ROLE_PERMISSIONS,
    Perm,
    Principal,
    RoleName,
    Scope,
    ScopeKind,
    granted_scope_allowed,
    resolve_scope,
)

BREB = 1
VIEWER = frozenset({"REB_REPORT_VIEWER"})
VIEWER_PERMS = frozenset(p.value for p in ROLE_PERMISSIONS[RoleName.REB_REPORT_VIEWER])


def viewer(
    granted: set[int],
    perms: frozenset[str] = VIEWER_PERMS,
    roles: frozenset[str] = VIEWER,
    pbs: int | None = None,
    org: int | None = BREB,
) -> Principal:
    return Principal(
        9,
        "v@example.test",
        pbs,
        roles,
        perms,
        resolve_scope(roles, pbs, granted, perms, org),
        organization_id=org,
    )


def test_the_read_only_set_is_reads_only_and_covers_the_viewer_defaults():
    assert READ_ONLY_PERMISSIONS == {
        "master_data:read",
        "entries:read",
        "reports:read",
        "forecast:read",
        "forecast:zone_read",
        "forecast:grid_read",  # GF-7
    }
    assert VIEWER_PERMS <= READ_ONLY_PERMISSIONS
    assert VIEWER_PERMS == {
        "master_data:read",
        "reports:read",
        "forecast:read",
        "forecast:zone_read",
        "forecast:grid_read",  # GF-7
    }  # entries:read undecided


def test_a_reb_viewer_reads_exactly_its_grants_and_has_no_default_pbs():
    s = viewer({2, 3}).scope
    assert s.kind is ScopeKind.GRANTED and s.pbs_id is None
    assert s.readable_pbs_ids == {2, 3}
    assert s.can_access_pbs(2) and s.can_access_pbs(3) and not s.can_access_pbs(4)
    with pytest.raises(Invalid):
        s.restrict_pbs_id(None)  # per-PBS views: must name a granted PBS
    assert s.restrict_pbs_id(3) == 3
    with pytest.raises(NotFound):
        s.restrict_pbs_id(4)  # existence is not revealed
    assert s.pbs_filter(None) == {2, 3}  # lists and totals: the granted PBS only
    assert s.pbs_filter(2) == {2}
    with pytest.raises(NotFound):
        s.pbs_filter(4)


def test_without_grants_a_reb_viewer_reads_nothing():
    s = viewer(set()).scope
    assert (
        s.kind is ScopeKind.GRANTED
        and s.readable_pbs_ids == frozenset()
        and s.pbs_filter(None) == frozenset()
    )
    with pytest.raises(NotFound):
        s.restrict_pbs_id(1)


@pytest.mark.parametrize(
    "perms",
    [
        VIEWER_PERMS | {"entries:write"},
        VIEWER_PERMS | {"users:read"},
        VIEWER_PERMS | {"audit:read"},
        VIEWER_PERMS | {"anything:new"},
    ],
)
def test_any_permission_beyond_read_only_removes_every_grant(perms: frozenset[str]):
    s = resolve_scope(VIEWER, None, {2}, perms, BREB)
    assert s.kind is ScopeKind.NONE and s.readable_pbs_ids == frozenset()


@pytest.mark.parametrize(
    "roles",
    [
        frozenset({"PBS_REPORT_VIEWER"}),
        frozenset({"PBS_OPERATOR"}),
        frozenset({"PBS_ADMIN"}),
        frozenset({"CUSTOM_READER"}),
        frozenset({"REB_REPORT_VIEWER", "PBS_OPERATOR"}),
    ],
)
def test_only_the_reb_report_viewer_role_may_use_grants(roles: frozenset[str]):
    assert not granted_scope_allowed(roles, VIEWER_PERMS, None, BREB)
    assert not granted_scope_allowed(roles, VIEWER_PERMS, 1, None)
    s = resolve_scope(roles, 1, {2}, VIEWER_PERMS, None)
    assert 2 not in s.readable_pbs_ids


def test_a_pbs_report_viewer_reads_only_its_own_pbs_and_ignores_grants():
    s = resolve_scope(
        {"PBS_REPORT_VIEWER"},
        1,
        {2, 3},
        frozenset(p.value for p in ROLE_PERMISSIONS[RoleName.PBS_REPORT_VIEWER]),
    )
    assert (
        s.kind is ScopeKind.PBS and s.readable_pbs_ids == {1} and s.granted_pbs_ids == frozenset()
    )
    assert s.restrict_pbs_id(None) == 1
    with pytest.raises(NotFound):
        s.restrict_pbs_id(2)


def test_a_reb_viewer_with_a_pbs_or_without_an_organization_gets_nothing():
    for pbs, org in ((1, BREB), (None, None), (1, None)):
        s = resolve_scope(VIEWER, pbs, {2}, VIEWER_PERMS, org)
        assert s.kind is ScopeKind.NONE and s.readable_pbs_ids == frozenset()
        with pytest.raises(Forbidden):
            s.pbs_filter(None)


def test_a_grant_never_reaches_a_write_or_another_account():
    granted = Scope(ScopeKind.GRANTED, granted_pbs_ids=frozenset({2}))
    with pytest.raises(ValueError):
        Principal(
            9,
            "o@example.test",
            None,
            frozenset({"PBS_OPERATOR"}),
            frozenset({"entries:write"}),
            granted,
            organization_id=BREB,
        )
    with pytest.raises(ValueError):
        Principal(
            9,
            "v@example.test",
            None,
            VIEWER,
            VIEWER_PERMS | {Perm.ENTRIES_APPROVE.value},
            granted,
            organization_id=BREB,
        )
    with pytest.raises(ValueError):
        Principal(
            9, "v@example.test", 7, VIEWER, VIEWER_PERMS, granted, organization_id=BREB
        )  # a REB viewer has no PBS
    with pytest.raises(ValueError):
        Principal(
            9, "v@example.test", None, VIEWER, VIEWER_PERMS, granted, organization_id=None
        )  # and belongs to BREB
    with pytest.raises(ValueError):
        Scope(ScopeKind.ALL, None, frozenset({2}))
    with pytest.raises(ValueError):
        Scope(ScopeKind.PBS, 1, frozenset({2}))
    with pytest.raises(ValueError):
        Scope(ScopeKind.GRANTED, 1, frozenset({2}))  # GRANTED has no own PBS
    Principal(
        9, "v@example.test", None, VIEWER, VIEWER_PERMS, granted, organization_id=BREB
    )  # the legitimate case
