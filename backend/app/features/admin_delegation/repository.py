from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.features.admin_delegation.models import AdminDelegationVersion as V

LOCK_KEY = 20261211  # transaction-scoped advisory lock that serialises delegation changes


@dataclass(frozen=True)
class InForce:
    version_no: int
    grants: frozenset[tuple[str, str]]


# 0039 renamed REPORT_VIEWER to PBS_REPORT_VIEWER (same role). Versions stored before it are immutable history and keep the old
# name; they are read under the current name. New versions can only use the new name (database guard).
_LEGACY_ROLE_NAMES = {"REPORT_VIEWER": "PBS_REPORT_VIEWER"}


def pairs(grants: list[str]) -> frozenset[tuple[str, str]]:
    """'PBS_OPERATOR:CREATE' -> ('PBS_OPERATOR', 'CREATE'); the database CHECK guarantees the shape."""
    out = set()
    for g in grants:
        role, action = g.split(":", 1)
        out.add((_LEGACY_ROLE_NAMES.get(role, role), action))
    return frozenset(out)


def latest(db: Session) -> V:
    row = db.scalar(select(V).order_by(V.version_no.desc()).limit(1))
    if row is None:
        raise RuntimeError("no admin delegation version exists (migration 0032 seeds the baseline)")
    return row


def in_force(db: Session) -> InForce:
    """The newest version applies NOW (changes are immediate)."""
    v = latest(db)
    return InForce(v.version_no, pairs(v.grants))


def versions(db: Session) -> list[V]:
    return list(db.scalars(select(V).order_by(V.version_no.desc())))


def lock_changes(db: Session) -> None:
    db.execute(select(func.pg_advisory_xact_lock(LOCK_KEY)))
