from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.features.eligibility.models import EligibilityPolicyVersion

ELIGIBILITY_LOCK_KEY = 20261210  # arbitrary constant: the transaction-scoped advisory lock that serialises policy changes


def versions(db: Session) -> list[EligibilityPolicyVersion]:
    """Every policy version, oldest first (a tiny table: the baseline plus the few changes ever made)."""
    return list(
        db.scalars(select(EligibilityPolicyVersion).order_by(EligibilityPolicyVersion.version_no))
    )


def version(db: Session, version_id: int) -> EligibilityPolicyVersion | None:
    return db.get(EligibilityPolicyVersion, version_id)


def lock_changes(db: Session) -> None:
    """Serialise concurrent changes with an advisory lock; chosen over FOR UPDATE so the runtime role needs no UPDATE privilege."""
    db.execute(select(func.pg_advisory_xact_lock(ELIGIBILITY_LOCK_KEY)))
