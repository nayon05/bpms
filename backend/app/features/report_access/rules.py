"""PBS grant administration (D-04 as amended by R1). `grant_problem` is PURE (no framework, no database); the trigger (0039) is
the backstop. Only an active REB_REPORT_VIEWER of an organization (BREB) without a PBS can receive a grant; a grant is the ONLY way
such an account reads a PBS (there is no home PBS)."""

from dataclasses import dataclass
from datetime import date

from app.core.exceptions import Conflict, Forbidden, Invalid
from app.core.permissions import READ_ONLY_PERMISSIONS, Perm, Principal, RoleName, ScopeKind


def require_manage(p: Principal) -> None:
    """report_access:manage AND the role SUPER_ADMIN or REB_ADMIN (owner approval of R1): a custom role given the permission still
    cannot widen anyone's scope."""
    p.require(Perm.REPORT_ACCESS_MANAGE)
    if (
        not (p.is_super_admin or RoleName.REB_ADMIN.value in p.roles)
        or p.scope.kind is not ScopeKind.ALL
    ):
        raise Forbidden(
            "Only a Super Admin or a REB admin manages PBS grants"
        )  # fail-closed: an inconsistent account gets nothing


@dataclass(frozen=True)
class Grantee:
    roles: frozenset[str]
    permissions: frozenset[str]
    is_active: bool
    pbs_id: int | None
    organization_id: int | None


def grant_problem(
    g: Grantee, pbs_id: int, valid_to: date | None, today: date
) -> tuple[str, str] | None:
    """(code, message) when the grant must be refused; checked in this order so the most basic fault is reported."""
    if g.roles != {RoleName.REB_REPORT_VIEWER.value}:
        return (
            "not_reb_report_viewer",
            "PBS can only be granted to an account whose role is REB_REPORT_VIEWER",
        )
    if not g.is_active:
        return "user_inactive", "The account is deactivated"
    if g.pbs_id is not None or g.organization_id is None:
        return (
            "not_breb_account",
            "A REB report viewer belongs to BREB and has no PBS of its own; correct the account first",
        )
    if not g.permissions <= READ_ONLY_PERMISSIONS:
        return "viewer_role_not_read_only", (
            "The REB_REPORT_VIEWER role currently holds a permission that is not read-only, so "
            "grants would not apply; restore the role's read-only permissions first"
        )
    if valid_to is not None and valid_to < today:
        return "valid_to_in_past", "The end date must be today or later (Asia/Dhaka)"
    return None


def state(revoked: bool, valid_to: date | None, today: date) -> str:
    """ACTIVE (applies now), ENDED (past its end date, never revoked) or REVOKED."""
    if revoked:
        return "REVOKED"
    return "ENDED" if valid_to is not None and valid_to < today else "ACTIVE"


class CodedConflict(Conflict):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class CodedInvalid(Invalid):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
