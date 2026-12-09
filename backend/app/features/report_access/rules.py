"""D-04 administration rules. `grant_problem` is PURE (no framework, no database); the trigger in 0031 is the backstop."""
from dataclasses import dataclass
from datetime import date

from app.core.exceptions import Conflict, Forbidden, Invalid
from app.core.permissions import EXTRA_SCOPE_PERMISSIONS, Perm, Principal, RoleName


def require_manage(p: Principal) -> None:
    """report_access:manage AND the SUPER_ADMIN role (a custom role given the permission still cannot widen anyone's scope)."""
    p.require(Perm.REPORT_ACCESS_MANAGE)
    if RoleName.SUPER_ADMIN.value not in p.roles:
        raise Forbidden()


@dataclass(frozen=True)
class Grantee:
    roles: frozenset[str]
    permissions: frozenset[str]
    is_active: bool
    home_pbs_id: int | None


def grant_problem(g: Grantee, pbs_id: int, valid_to: date | None, today: date) -> tuple[str, str] | None:
    """(code, message) when the grant must be refused; checked in this order so the most basic fault is reported."""
    if g.roles != {RoleName.REPORT_VIEWER.value}:
        return "not_report_viewer", "Extra PBS can only be granted to an account whose role is REPORT_VIEWER"
    if not g.is_active:
        return "user_inactive", "The account is deactivated"
    if g.home_pbs_id is None:
        return "no_home_pbs", "The report viewer has no home PBS; assign one first"
    if pbs_id == g.home_pbs_id:
        return "home_pbs", "This is the viewer's own PBS, which they can always read"
    if not g.permissions <= EXTRA_SCOPE_PERMISSIONS:
        return "viewer_role_not_read_only", ("The REPORT_VIEWER role currently holds a permission that is not read-only, so extra PBS "
                                             "would not apply; restore the role's read-only permissions first")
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
