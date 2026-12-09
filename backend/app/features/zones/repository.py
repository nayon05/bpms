from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.core.permissions import Scope, ScopeKind
from app.features.pbs.models import Pbs
from app.features.zones.models import Zone


def scoped(scope: Scope) -> Select[Any]:
    """ALL sees every zone; a PBS-scoped user sees only the zone of their own PBS."""
    stmt = select(Zone).order_by(Zone.code)
    if scope.kind is ScopeKind.ALL:
        return stmt
    return stmt.where(Zone.id.in_(select(Pbs.zone_id).where(Pbs.id.in_(scope.readable_pbs_ids))))


def get(db: Session, scope: Scope, zone_id: int) -> Zone | None:
    return db.scalars(scoped(scope).where(Zone.id == zone_id)).first()
