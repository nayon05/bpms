"""Roles, permissions and data scope. PURE Python (no framework imports) so it is easy to test.

The database is the runtime source of truth (roles -> permissions). ROLE_PERMISSIONS below is the seed definition copied into
the migrations (0007 and later; the seven-role matrix in 0039); an integration test asserts DB == this mapping.

Three independent things (R1, migration 0039):
* ORGANIZATION: SUPER_ADMIN belongs to none; the REB roles belong to BREB; PBS roles belong to their PBS. Membership NEVER grants
  anything; it is only checked for consistency with the role (database, at commit).
* DATA SCOPE comes from the role alone: ALL (SUPER_ADMIN, REB_ADMIN, REB_OPERATOR), PBS (own PBS: the three PBS roles),
  GRANTED (REB_REPORT_VIEWER: exactly its grants in force, no home PBS), NONE.
* SUPER ADMIN status comes from the SUPER_ADMIN role alone (`Principal.is_super_admin`); ALL scope never implies it. The
  SUPER_ADMIN_RESERVED permissions work only for a super admin, whatever a role was seeded with (`Principal.has`), and the
  database refuses to map them to any other role (`permissions.reserved`).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from app.core.exceptions import Forbidden, Invalid, NotFound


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
    REPORT_ACCESS_MANAGE = "report_access:manage"  # D-04/R1: PBS grants for REB report viewers; SUPER_ADMIN, REB_ADMIN (role-checked)
    ADMIN_DELEGATION_MANAGE = "admin_delegation:manage"  # D-05: what PBS admins may do to users; SUPER_ADMIN only by seed (0032) AND role check
    FORECAST_READ = "forecast:read"
    FORECAST_ZONE_READ = (
        "forecast:zone_read"  # 0039: Zone forecasts; deliberately NOT implied by forecast:read
    )
    FORECAST_GRID_READ = "forecast:grid_read"  # 0040 (GF-7): Grid forecasts; ALL scope only (GF-8); NOT implied by forecast:read
    FORECAST_TRAIN = "forecast:train"
    FORECAST_PROMOTE = "forecast:promote"
    FORECAST_TARGET_MANAGE = "forecast:target_manage"  # create/edit DRAFT target definitions
    FORECAST_TARGET_APPROVE = "forecast:target_approve"  # approve/retire (business sign-off)
    SCHEDULES_READ = "schedules:read"  # operational-time / TOU schedule administration (Task 5); SUPER_ADMIN only by seed
    SCHEDULES_MANAGE = "schedules:manage"  # ... and the service ALSO requires the SUPER_ADMIN role, so a custom role cannot bypass it


class RoleName(StrEnum):
    SUPER_ADMIN = "SUPER_ADMIN"
    REB_ADMIN = "REB_ADMIN"
    REB_OPERATOR = "REB_OPERATOR"
    REB_REPORT_VIEWER = "REB_REPORT_VIEWER"
    PBS_ADMIN = "PBS_ADMIN"
    PBS_OPERATOR = "PBS_OPERATOR"
    PBS_REPORT_VIEWER = "PBS_REPORT_VIEWER"  # 0039: was REPORT_VIEWER (same role id)


REB_ROLES: frozenset[str] = frozenset(
    {RoleName.REB_ADMIN.value, RoleName.REB_OPERATOR.value, RoleName.REB_REPORT_VIEWER.value}
)
PBS_ROLES: frozenset[str] = frozenset(
    {RoleName.PBS_ADMIN.value, RoleName.PBS_OPERATOR.value, RoleName.PBS_REPORT_VIEWER.value}
)

# Owner-approved reserved set (R1 approval, 2026-12-10): only a SUPER_ADMIN can ever use these. Mirrors `permissions.reserved`
# (0039, parity-tested).
SUPER_ADMIN_RESERVED: frozenset[Perm] = frozenset(
    {
        Perm.AUDIT_READ,
        Perm.FORECAST_PROMOTE,
        Perm.FORECAST_TARGET_APPROVE,
        Perm.ENTRIES_UNLOCK,
        Perm.SCHEDULES_READ,
        Perm.SCHEDULES_MANAGE,
        Perm.ANOMALIES_CONFIGURE,
        Perm.ELIGIBILITY_CONFIGURE,
        Perm.ADMIN_DELEGATION_MANAGE,
    }
)
_RESERVED_CODES: frozenset[str] = frozenset(x.value for x in SUPER_ADMIN_RESERVED)

_READ = {Perm.MASTER_DATA_READ, Perm.ENTRIES_READ, Perm.REPORTS_READ, Perm.FORECAST_READ}
# A REB_REPORT_VIEWER's grants apply only while EVERY permission the account holds is one of these (fail-closed: a viewer role
# later given any write, manage or administrative permission gets no PBS at all, and the database revokes its grants).
READ_ONLY_PERMISSIONS: frozenset[str] = frozenset(
    x.value for x in (_READ | {Perm.FORECAST_ZONE_READ, Perm.FORECAST_GRID_READ})
)

# The owner-approved R1 matrix (2026-12-10). REB_ADMIN's users:manage is limited by app.features.users.rules (who may manage whom),
# and report_access:manage by app.features.report_access.rules; a permission alone never decides authority over accounts.
ROLE_PERMISSIONS: dict[RoleName, frozenset[Perm]] = {
    RoleName.SUPER_ADMIN: frozenset(Perm),
    RoleName.REB_ADMIN: frozenset(
        _READ
        | {
            Perm.USERS_READ,
            Perm.USERS_MANAGE,
            Perm.MASTER_DATA_MANAGE,
            Perm.ENTRIES_APPROVE,
            Perm.ENTRIES_CORRECT,
            Perm.ENTRIES_LOCK,
            Perm.FORECAST_ZONE_READ,
            Perm.FORECAST_GRID_READ,
            Perm.FORECAST_TRAIN,
            Perm.FORECAST_TARGET_MANAGE,
            Perm.ANOMALIES_REVIEW,
            Perm.REPORT_ACCESS_MANAGE,
        }
    ),
    # R1 amendment (owner, 2026-12-11, migration 0042): enters and submits hourly entries for every PBS (ALL scope)
    RoleName.REB_OPERATOR: frozenset(
        _READ
        | {
            Perm.ENTRIES_WRITE,
            Perm.ENTRIES_SUBMIT,
            Perm.FORECAST_ZONE_READ,
            Perm.FORECAST_GRID_READ,
            Perm.ANOMALIES_REVIEW,
        }
    ),
    RoleName.REB_REPORT_VIEWER: frozenset(
        {
            Perm.MASTER_DATA_READ,
            Perm.REPORTS_READ,
            Perm.FORECAST_READ,
            Perm.FORECAST_ZONE_READ,
            Perm.FORECAST_GRID_READ,
        }
    ),
    RoleName.PBS_ADMIN: frozenset(
        _READ
        | {
            Perm.USERS_READ,
            Perm.USERS_MANAGE,
            Perm.ENTRIES_WRITE,
            Perm.ENTRIES_SUBMIT,
            Perm.ENTRIES_APPROVE,
            Perm.ENTRIES_CORRECT,
            Perm.ENTRIES_LOCK,
            Perm.ANOMALIES_REVIEW,
        }
    ),
    RoleName.PBS_OPERATOR: frozenset(_READ | {Perm.ENTRIES_WRITE, Perm.ENTRIES_SUBMIT}),
    RoleName.PBS_REPORT_VIEWER: frozenset(_READ),
}


class ScopeKind(StrEnum):
    ALL = "ALL"  # every PBS (SUPER_ADMIN, REB_ADMIN, REB_OPERATOR) -- NOT a sign of super admin status
    PBS = "PBS"  # exactly the account's own PBS
    GRANTED = (
        "GRANTED"  # exactly the PBS granted to a REB_REPORT_VIEWER now; no home PBS, no default PBS
    )
    NONE = "NONE"


@dataclass(frozen=True)
class Scope:
    """`pbs_id` is the OWN PBS of a PBS scope (the default for per-PBS views, and the only PBS any write can reach).
    `granted_pbs_ids` exist only on a GRANTED scope, which has no own PBS: a per-PBS request must name one of them."""

    kind: ScopeKind
    pbs_id: int | None = None
    granted_pbs_ids: frozenset[int] = frozenset()

    def __post_init__(self) -> None:
        if self.kind is ScopeKind.PBS and self.pbs_id is None:
            raise ValueError("a PBS scope needs its PBS")
        if self.kind is not ScopeKind.PBS and self.pbs_id is not None:
            raise ValueError("only a PBS scope has an own PBS")
        if self.granted_pbs_ids and self.kind is not ScopeKind.GRANTED:
            raise ValueError("granted PBS exist only on a GRANTED scope")

    @property
    def readable_pbs_ids(self) -> frozenset[int]:
        """Every PBS this scope may read (empty for NONE). Not meaningful for ALL: callers check `kind` first."""
        if self.kind is ScopeKind.PBS and self.pbs_id is not None:
            return frozenset({self.pbs_id})
        if self.kind is ScopeKind.GRANTED:
            return self.granted_pbs_ids
        return frozenset()

    def can_access_pbs(self, pbs_id: int) -> bool:
        if self.kind is ScopeKind.ALL:
            return True
        return pbs_id in self.readable_pbs_ids

    def ensure_visible(self) -> None:
        """Deny accounts that have no data scope at all."""
        if self.kind is ScopeKind.NONE:
            raise Forbidden("No data scope is assigned to this account")

    def restrict_pbs_id(self, requested: int | None) -> int | None:
        """Resolve a client-supplied PBS filter against the server-side scope.

        Returns the PBS id to filter by (None = no PBS filter, only possible for ALL scope). A PBS scope defaults to its own PBS;
        a GRANTED scope has no default (422: choose one). Cross-scope requests raise NotFound so existence is not leaked.
        """
        if self.kind is ScopeKind.ALL:
            return requested
        if self.kind is ScopeKind.NONE:
            raise Forbidden("No data scope is assigned to this account")
        if requested is None:
            if self.kind is ScopeKind.GRANTED:
                raise Invalid("Choose a PBS you have been granted")
            return self.pbs_id
        if requested not in self.readable_pbs_ids:
            raise NotFound()
        return requested

    def pbs_filter(self, requested: int | None) -> frozenset[int] | None:
        """For LISTS and TOTALS: the PBS ids to include (None = no filter, only for ALL). Nothing requested = every readable PBS;
        a requested PBS outside the scope is 404, exactly like `restrict_pbs_id`."""
        if self.kind is ScopeKind.ALL:
            return None if requested is None else frozenset({requested})
        if self.kind is ScopeKind.NONE:
            raise Forbidden("No data scope is assigned to this account")
        if requested is None:
            return self.readable_pbs_ids
        return frozenset({self.restrict_pbs_id(requested)})  # type: ignore[arg-type]  # never None for a named PBS


def granted_scope_allowed(
    roles: Iterable[str],
    permissions: Iterable[str],
    pbs_id: int | None,
    organization_id: int | None,
) -> bool:
    """May this account use PBS grants at all? Only a REB_REPORT_VIEWER (its only role) of an organization, without a PBS, whose
    permissions are all read-only. Anything else -> grants are ignored (and the database revokes them on any role/PBS/active change)."""
    return (
        set(roles) == {RoleName.REB_REPORT_VIEWER.value}
        and pbs_id is None
        and organization_id is not None
        and set(permissions) <= READ_ONLY_PERMISSIONS
    )


def resolve_scope(
    roles: Iterable[str],
    pbs_id: int | None,
    granted_pbs_ids: Iterable[int] = (),
    permissions: Iterable[str] = (),
    organization_id: int | None = None,
) -> Scope:
    """Scope comes from DB-loaded roles, users.pbs_id / organization_id and grants, never from client input. Fail-closed: any
    combination the role table does not allow gets NONE."""
    roles = set(roles)
    if RoleName.SUPER_ADMIN.value in roles:
        return Scope(ScopeKind.ALL)
    if roles & REB_ROLES:
        if len(roles) != 1 or pbs_id is not None or organization_id is None:
            return Scope(ScopeKind.NONE)
        if roles <= {RoleName.REB_ADMIN.value, RoleName.REB_OPERATOR.value}:
            return Scope(ScopeKind.ALL)
        if granted_scope_allowed(roles, permissions, pbs_id, organization_id):
            return Scope(ScopeKind.GRANTED, granted_pbs_ids=frozenset(granted_pbs_ids))
        return Scope(ScopeKind.NONE)
    if pbs_id is not None and organization_id is None:
        return Scope(ScopeKind.PBS, pbs_id)
    return Scope(
        ScopeKind.NONE
    )  # a PBS-level account without a PBS (or with an organization) sees nothing


@dataclass(frozen=True)
class Principal:
    user_id: int
    email: str
    pbs_id: int | None
    roles: frozenset[str]
    permissions: frozenset[str]
    scope: Scope
    must_change_password: bool = False
    organization_id: int | None = None

    def __post_init__(self) -> None:
        # Fail-closed invariants: grants exist ONLY on a read-only REB_REPORT_VIEWER (so no write path can ever reach them), and a
        # PBS scope is always the account's own PBS.
        if self.scope.kind is ScopeKind.GRANTED and not granted_scope_allowed(
            self.roles, self.permissions, self.pbs_id, self.organization_id
        ):
            raise ValueError(
                "a GRANTED scope is only allowed for a read-only REB_REPORT_VIEWER without a PBS"
            )
        if self.scope.kind is ScopeKind.PBS and self.scope.pbs_id != self.pbs_id:
            raise ValueError("the scope's PBS must be the account's PBS")

    @property
    def is_super_admin(self) -> bool:
        """THE one test for super admin status: the SUPER_ADMIN role. Data scope (ALL) and organization never imply it."""
        return RoleName.SUPER_ADMIN.value in self.roles

    def has(self, perm: Perm) -> bool:
        """A reserved permission counts only for a super admin, whatever the account's role was seeded with."""
        if perm.value in _RESERVED_CODES and not self.is_super_admin:
            return False
        return perm.value in self.permissions

    def require(self, perm: Perm) -> None:
        if not self.has(perm):
            raise Forbidden()

    def require_super_admin(self) -> None:
        if not self.is_super_admin:
            raise Forbidden()


def effective_permissions(roles: Iterable[str], permissions: Iterable[str]) -> frozenset[str]:
    """What the account may actually use: reserved permissions are removed unless it is a super admin (layer 1 of 3)."""
    perms = frozenset(permissions)
    return perms if RoleName.SUPER_ADMIN.value in set(roles) else perms - _RESERVED_CODES
