"""Roles, permissions and data scope. PURE Python (no framework imports) so it is easy to test.

The database is the runtime source of truth (roles -> permissions). ROLE_PERMISSIONS below is the
seed definition copied into migration 0007; an integration test asserts DB == this mapping.
The role->permission split is a PROPOSAL awaiting business confirmation.
"""
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from app.core.exceptions import Forbidden, NotFound


class Perm(StrEnum):
    USERS_READ = "users:read"
    USERS_MANAGE = "users:manage"
    MASTER_DATA_READ = "master_data:read"
    MASTER_DATA_MANAGE = "master_data:manage"
    ENTRIES_READ = "entries:read"
    ENTRIES_WRITE = "entries:write"
    ENTRIES_SUBMIT = "entries:submit"
    ENTRIES_APPROVE = "entries:approve"
    ENTRIES_CORRECT = "entries:correct"
    ENTRIES_LOCK = "entries:lock"
    ENTRIES_UNLOCK = "entries:unlock"
    REPORTS_READ = "reports:read"
    AUDIT_READ = "audit:read"
    ANOMALIES_REVIEW = "anomalies:review"  # D4: confirm/dismiss data flags; deliberately NOT tied to entries:approve
    ANOMALIES_CONFIGURE = "anomalies:configure"  # U-8: flat-run threshold; SUPER_ADMIN only by seed (0029) AND role check
    ELIGIBILITY_CONFIGURE = "eligibility:configure"  # D-02: entry-eligibility policy; SUPER_ADMIN only by seed (0030) AND role check
    REPORT_ACCESS_MANAGE = "report_access:manage"    # D-04: extra PBS for report viewers; SUPER_ADMIN only by seed (0031) AND role check
    ADMIN_DELEGATION_MANAGE = "admin_delegation:manage"  # D-05: what PBS admins may do to users; SUPER_ADMIN only by seed (0032) AND role check
    FORECAST_READ = "forecast:read"
    FORECAST_TRAIN = "forecast:train"
    FORECAST_PROMOTE = "forecast:promote"
    FORECAST_TARGET_MANAGE = "forecast:target_manage"    # create/edit DRAFT target definitions
    FORECAST_TARGET_APPROVE = "forecast:target_approve"  # approve/retire (business sign-off)
    SCHEDULES_READ = "schedules:read"      # operational-time / TOU schedule administration (Task 5); SUPER_ADMIN only by seed
    SCHEDULES_MANAGE = "schedules:manage"  # ... and the service ALSO requires the SUPER_ADMIN role, so a custom role cannot bypass it


class RoleName(StrEnum):
    SUPER_ADMIN = "SUPER_ADMIN"
    PBS_ADMIN = "PBS_ADMIN"
    PBS_OPERATOR = "PBS_OPERATOR"
    REPORT_VIEWER = "REPORT_VIEWER"


_READ = {Perm.MASTER_DATA_READ, Perm.ENTRIES_READ, Perm.REPORTS_READ, Perm.FORECAST_READ}
# D-04: extra PBS apply only while EVERY permission the account holds is one of these (fail-closed: a viewer role later given
# any write, manage or administrative permission loses its extra PBS, so they can never widen a write).
EXTRA_SCOPE_PERMISSIONS: frozenset[str] = frozenset(x.value for x in _READ)

ROLE_PERMISSIONS: dict[RoleName, frozenset[Perm]] = {
    RoleName.SUPER_ADMIN: frozenset(Perm),
    RoleName.PBS_ADMIN: frozenset(
        _READ | {Perm.USERS_READ, Perm.USERS_MANAGE, Perm.ENTRIES_WRITE, Perm.ENTRIES_SUBMIT,
                 Perm.ENTRIES_APPROVE, Perm.ENTRIES_CORRECT, Perm.ENTRIES_LOCK, Perm.ANOMALIES_REVIEW}
    ),
    RoleName.PBS_OPERATOR: frozenset(_READ | {Perm.ENTRIES_WRITE, Perm.ENTRIES_SUBMIT}),
    RoleName.REPORT_VIEWER: frozenset(_READ),
}


class ScopeKind(StrEnum):
    ALL = "ALL"
    PBS = "PBS"
    NONE = "NONE"


@dataclass(frozen=True)
class Scope:
    """`pbs_id` is the HOME PBS (the default for per-PBS views, and the only PBS any write can reach). `extra_pbs_ids` are D-04
    read-only grants for a report viewer; `Principal` refuses them for any account that is not a read-only REPORT_VIEWER."""

    kind: ScopeKind
    pbs_id: int | None = None
    extra_pbs_ids: frozenset[int] = frozenset()

    def __post_init__(self) -> None:
        if self.extra_pbs_ids and (self.kind is not ScopeKind.PBS or self.pbs_id is None or self.pbs_id in self.extra_pbs_ids):
            raise ValueError("extra PBS need a PBS scope with a home PBS that is not among them")

    @property
    def readable_pbs_ids(self) -> frozenset[int]:
        """Every PBS this scope may read (empty for NONE). Not meaningful for ALL: callers check `kind` first."""
        if self.kind is ScopeKind.PBS and self.pbs_id is not None:
            return frozenset({self.pbs_id}) | self.extra_pbs_ids
        return frozenset()

    def can_access_pbs(self, pbs_id: int) -> bool:
        if self.kind is ScopeKind.ALL:
            return True
        return self.kind is ScopeKind.PBS and pbs_id in self.readable_pbs_ids

    def ensure_visible(self) -> None:
        """Deny accounts that have no data scope at all (non-super user without a PBS)."""
        if self.kind is ScopeKind.NONE:
            raise Forbidden("No data scope is assigned to this account")

    def restrict_pbs_id(self, requested: int | None) -> int | None:
        """Resolve a client-supplied PBS filter against the server-side scope.

        Returns the PBS id to filter by (None = no PBS filter, only possible for ALL scope).
        Cross-scope requests raise NotFound so existence is not leaked.
        """
        if self.kind is ScopeKind.ALL:
            return requested
        if self.kind is ScopeKind.NONE:
            raise Forbidden("No data scope is assigned to this account")
        if requested is None:
            return self.pbs_id                      # per-PBS views default to the HOME PBS (D-04: "defaults to own PBS")
        if requested not in self.readable_pbs_ids:
            raise NotFound()
        return requested

    def pbs_filter(self, requested: int | None) -> frozenset[int] | None:
        """For LISTS and TOTALS: the PBS ids to include (None = no filter, only for ALL). Nothing requested = every readable PBS
        (home + D-04 grants); a requested PBS outside the scope is 404, exactly like `restrict_pbs_id`."""
        if self.kind is ScopeKind.ALL:
            return None if requested is None else frozenset({requested})
        if self.kind is ScopeKind.NONE:
            raise Forbidden("No data scope is assigned to this account")
        if requested is None:
            return self.readable_pbs_ids
        return frozenset({self.restrict_pbs_id(requested)})  # type: ignore[arg-type]  # PBS scope: never None here


def extra_scope_allowed(roles: Iterable[str], permissions: Iterable[str], pbs_id: int | None) -> bool:
    """D-04: may this account use extra PBS at all? Only a REPORT_VIEWER (its only role) with a home PBS whose permissions are all
    read-only. Anything else -> grants are ignored (and the database revokes them on a role/PBS/active change)."""
    return (set(roles) == {RoleName.REPORT_VIEWER.value} and pbs_id is not None
            and set(permissions) <= EXTRA_SCOPE_PERMISSIONS)


def resolve_scope(roles: Iterable[str], pbs_id: int | None, extra_pbs_ids: Iterable[int] = (),
                  permissions: Iterable[str] = ()) -> Scope:
    """Scope comes from DB-loaded roles, users.pbs_id and D-04 grants, never from client input."""
    roles = set(roles)
    if RoleName.SUPER_ADMIN in roles:
        return Scope(ScopeKind.ALL)
    if pbs_id is not None:
        extra = frozenset(extra_pbs_ids) - {pbs_id} if extra_scope_allowed(roles, permissions, pbs_id) else frozenset()
        return Scope(ScopeKind.PBS, pbs_id, extra)
    return Scope(ScopeKind.NONE)  # non-super user without a PBS sees nothing


@dataclass(frozen=True)
class Principal:
    user_id: int
    email: str
    pbs_id: int | None
    roles: frozenset[str]
    permissions: frozenset[str]
    scope: Scope
    must_change_password: bool = False

    def __post_init__(self) -> None:
        # D-04 fail-closed invariant: extra PBS exist ONLY on a read-only REPORT_VIEWER, so no write path can ever reach them.
        if self.scope.extra_pbs_ids and not extra_scope_allowed(self.roles, self.permissions, self.pbs_id):
            raise ValueError("extra PBS are only allowed for a read-only REPORT_VIEWER")
        if self.scope.extra_pbs_ids and self.scope.pbs_id != self.pbs_id:
            raise ValueError("the scope's home PBS must be the account's PBS")

    def has(self, perm: Perm) -> bool:
        return perm.value in self.permissions

    def require(self, perm: Perm) -> None:
        if not self.has(perm):
            raise Forbidden()
