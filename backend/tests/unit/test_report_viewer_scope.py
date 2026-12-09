"""D-04: the set-valued PBS scope and its fail-closed invariant (pure; no database)."""
import pytest

from app.core.exceptions import Forbidden, NotFound
from app.core.permissions import (
    EXTRA_SCOPE_PERMISSIONS,
    ROLE_PERMISSIONS,
    Perm,
    Principal,
    RoleName,
    Scope,
    ScopeKind,
    extra_scope_allowed,
    resolve_scope,
)

VIEWER = frozenset({"REPORT_VIEWER"})
VIEWER_PERMS = frozenset(p.value for p in ROLE_PERMISSIONS[RoleName.REPORT_VIEWER])


def viewer(extra: set[int], perms: frozenset[str] = VIEWER_PERMS, roles: frozenset[str] = VIEWER, home: int | None = 1) -> Principal:
    return Principal(9, "v@example.test", home, roles, perms, resolve_scope(roles, home, extra, perms))


def test_the_extra_scope_permissions_are_exactly_the_viewer_defaults_and_all_read_only():
    assert EXTRA_SCOPE_PERMISSIONS == VIEWER_PERMS == {"master_data:read", "entries:read", "reports:read", "forecast:read"}
    assert all(p.endswith(":read") for p in EXTRA_SCOPE_PERMISSIONS)


def test_a_read_only_viewer_reads_home_plus_grants_and_defaults_to_home():
    s = viewer({2, 3}).scope
    assert s.readable_pbs_ids == {1, 2, 3} and s.pbs_id == 1
    assert all(s.can_access_pbs(x) for x in (1, 2, 3)) and not s.can_access_pbs(4)
    assert s.restrict_pbs_id(None) == 1                       # per-PBS views: own PBS by default
    assert s.restrict_pbs_id(3) == 3
    with pytest.raises(NotFound):
        s.restrict_pbs_id(4)                                  # existence is not revealed
    assert s.pbs_filter(None) == {1, 2, 3}                    # lists and totals: every readable PBS
    assert s.pbs_filter(2) == {2}
    with pytest.raises(NotFound):
        s.pbs_filter(4)


def test_without_grants_nothing_changes():
    s = viewer(set()).scope
    assert s.readable_pbs_ids == {1} and s.pbs_filter(None) == {1} and s.restrict_pbs_id(None) == 1
    with pytest.raises(NotFound):
        s.restrict_pbs_id(2)


@pytest.mark.parametrize("perms", [VIEWER_PERMS | {"entries:write"}, VIEWER_PERMS | {"users:read"}, VIEWER_PERMS | {"audit:read"},
                                   VIEWER_PERMS | {"anything:new"}])
def test_any_permission_beyond_read_only_drops_the_grants(perms: frozenset[str]):
    assert viewer({2}, perms=perms).scope.readable_pbs_ids == {1}


@pytest.mark.parametrize("roles", [frozenset({"PBS_OPERATOR"}), frozenset({"PBS_ADMIN"}), frozenset({"CUSTOM_READER"}),
                                   frozenset({"REPORT_VIEWER", "PBS_OPERATOR"})])
def test_only_the_report_viewer_role_may_use_grants(roles: frozenset[str]):
    perms = VIEWER_PERMS if "PBS_OPERATOR" not in roles else VIEWER_PERMS | {"entries:write"}
    assert viewer({2}, perms=perms, roles=roles).scope.readable_pbs_ids == {1}


def test_super_admin_and_accounts_without_a_home_pbs():
    assert resolve_scope({"SUPER_ADMIN"}, None, {2}, VIEWER_PERMS).kind is ScopeKind.ALL
    s = resolve_scope(VIEWER, None, {2}, VIEWER_PERMS)
    assert s.kind is ScopeKind.NONE and s.readable_pbs_ids == frozenset()
    with pytest.raises(Forbidden):
        s.pbs_filter(None)
    assert not extra_scope_allowed(VIEWER, VIEWER_PERMS, None)
    a = resolve_scope({"SUPER_ADMIN"}, None)
    assert a.pbs_filter(None) is None and a.pbs_filter(5) == {5} and a.restrict_pbs_id(None) is None


def test_a_grant_of_the_home_pbs_is_ignored():
    assert viewer({1, 2}).scope.extra_pbs_ids == {2}


def test_the_invariant_refuses_a_hand_built_principal_that_would_widen_a_write():
    widened = Scope(ScopeKind.PBS, 1, frozenset({2}))
    with pytest.raises(ValueError):
        Principal(9, "o@example.test", 1, frozenset({"PBS_OPERATOR"}), frozenset({"entries:write"}), widened)
    with pytest.raises(ValueError):
        Principal(9, "v@example.test", 1, VIEWER, VIEWER_PERMS | {Perm.ENTRIES_APPROVE.value}, widened)
    with pytest.raises(ValueError):
        Principal(9, "v@example.test", 7, VIEWER, VIEWER_PERMS, widened)       # scope home differs from the account
    with pytest.raises(ValueError):
        Scope(ScopeKind.ALL, None, frozenset({2}))
    with pytest.raises(ValueError):
        Scope(ScopeKind.PBS, 1, frozenset({1}))
    Principal(9, "v@example.test", 1, VIEWER, VIEWER_PERMS, widened)          # the legitimate case is accepted
