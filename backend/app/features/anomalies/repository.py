from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.core.permissions import Scope, ScopeKind
from app.features.anomalies.models import AnomalyDetection as A


def scoped(scope: Scope) -> Select[Any]:
    """anomaly_detections.pbs_id is the PBS attributed at the time, so scope filtering is direct."""
    stmt = select(A).order_by(A.ts_start.desc(), A.id.desc())
    if scope.kind is not ScopeKind.ALL:
        stmt = stmt.where(A.pbs_id == scope.pbs_id)
    return stmt


def get(db: Session, scope: Scope, anomaly_id: int, *, for_update: bool = False) -> A | None:
    stmt = scoped(scope).where(A.id == anomaly_id)
    if for_update:
        stmt = stmt.with_for_update()
    return db.scalars(stmt).first()
