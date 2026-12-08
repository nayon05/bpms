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
    kind: ScopeKind
    pbs_id: int | None = None

    def can_access_pbs(self, pbs_id: int) -> bool:
        if self.kind is ScopeKind.ALL:
            return True
        return self.kind is ScopeKind.PBS and self.pbs_id == pbs_id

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
            return self.pbs_id
        if requested != self.pbs_id:
            raise NotFound()
        return requested


def resolve_scope(roles: Iterable[str], pbs_id: int | None) -> Scope:
    """Scope comes from DB-loaded roles and users.pbs_id, never from client input."""
    if RoleName.SUPER_ADMIN in set(roles):
        return Scope(ScopeKind.ALL)
    if pbs_id is not None:
        return Scope(ScopeKind.PBS, pbs_id)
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

    def has(self, perm: Perm) -> bool:
        return perm.value in self.permissions

    def require(self, perm: Perm) -> None:
        if not self.has(perm):
            raise Forbidden()
