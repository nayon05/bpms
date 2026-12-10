"""D-02 administration: the role check and coded errors (PURE apart from the exception types)."""
from app.core.exceptions import Conflict, Invalid
from app.core.permissions import Perm, Principal


def require_configure(p: Principal) -> None:
    """Reading the history or changing the policy needs eligibility:configure AND the SUPER_ADMIN role, so a custom role that
    is later given the permission still cannot change what counts as evidence."""
    p.require(Perm.ELIGIBILITY_CONFIGURE)
    p.require_super_admin()            # THE super admin test (Principal.is_super_admin), never the data scope


class CodedConflict(Conflict):
    """409 with a specific machine-readable code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class CodedInvalid(Invalid):
    """422 with a specific machine-readable code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
