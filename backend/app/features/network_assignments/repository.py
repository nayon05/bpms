from datetime import date
from typing import Any

from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session

from app.core.permissions import Scope, ScopeKind
from app.features.network_assignments.models import FeederPbsAssignment as A


def scoped(scope: Scope) -> Select[Any]:
    stmt = select(A).order_by(A.feeder_id, A.effective_from)
    if scope.kind is not ScopeKind.ALL:
        stmt = stmt.where(A.pbs_id.in_(scope.readable_pbs_ids))
    return stmt


def get(db: Session, scope: Scope, assignment_id: int) -> A | None:
    return db.scalars(scoped(scope).where(A.id == assignment_id)).first()


def filter_as_of(stmt: Select[Any], day: date) -> Select[Any]:
    """Inclusive boundaries: effective_from <= day <= effective_to (NULL = open-ended)."""
    return stmt.where(A.effective_from <= day, or_(A.effective_to.is_(None), A.effective_to >= day))


def for_feeder_locked(db: Session, feeder_id: int) -> list[A]:
    return list(
        db.scalars(
            select(A).where(A.feeder_id == feeder_id).order_by(A.effective_from).with_for_update()
        )
    )
