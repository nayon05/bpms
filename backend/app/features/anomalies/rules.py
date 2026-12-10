"""Review rules for anomaly flags and the U-8 configuration role check (PURE apart from the exception types)."""
from app.core.exceptions import Conflict, Invalid
from app.core.permissions import Perm, Principal

OPEN = "OPEN"
REVIEW_OUTCOMES = ("DISMISSED", "CONFIRMED")


def can_review(current_status: str) -> bool:
    """Only an OPEN flag can be reviewed. A decision is final: change it by adding a new flag, not by
    rewriting the old one (the evidence and the decision are both part of the record)."""
    return current_status == OPEN


def require_configure(p: Principal) -> None:
    """U-8: reading or changing the flat-run threshold needs anomalies:configure AND the SUPER_ADMIN role, so a custom role
    that is later given the permission still cannot change detection settings."""
    p.require(Perm.ANOMALIES_CONFIGURE)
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
