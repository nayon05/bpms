from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.core.permissions import Scope, ScopeKind
from app.features.feeders.models import Feeder
from app.features.network_assignments.models import FeederPbsAssignment


def scoped(scope: Scope) -> Select[Any]:
    """PBS-scoped users see only feeders that have (or had) an assignment to their PBS."""
    stmt = select(Feeder).order_by(Feeder.grid_id, Feeder.code)
    if scope.kind is not ScopeKind.ALL:
        stmt = stmt.where(
            Feeder.id.in_(
                select(FeederPbsAssignment.feeder_id).where(
                    FeederPbsAssignment.pbs_id.in_(scope.readable_pbs_ids)
                )
            )
        )
    return stmt


def get(db: Session, scope: Scope, feeder_id: int) -> Feeder | None:
    return db.scalars(scoped(scope).where(Feeder.id == feeder_id)).first()
