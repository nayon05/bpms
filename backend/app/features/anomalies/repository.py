from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.permissions import Scope, ScopeKind
from app.features.anomalies.models import AnomalyDetection as A
from app.features.anomalies.models import AnomalyFlatRunVersion


def scoped(scope: Scope) -> Select[Any]:
    """anomaly_detections.pbs_id is the PBS attributed at the time, so scope filtering is direct."""
    stmt = select(A).order_by(A.ts_start.desc(), A.id.desc())
    if scope.kind is not ScopeKind.ALL:
        stmt = stmt.where(A.pbs_id.in_(scope.readable_pbs_ids))
    return stmt


def get(db: Session, scope: Scope, anomaly_id: int, *, for_update: bool = False) -> A | None:
    stmt = scoped(scope).where(A.id == anomaly_id)
    if for_update:
        stmt = stmt.with_for_update()
    return db.scalars(stmt).first()


# ---- U-8 flat-run threshold versions (global; no scope) --------------------------------------------------------------
FLAT_RUN_LOCK_KEY = 20261209  # arbitrary constant: the transaction-scoped advisory lock that serialises threshold changes


def flat_run_versions(db: Session) -> list[AnomalyFlatRunVersion]:
    """Every threshold version, oldest first (a tiny table: the baseline plus the few changes ever made)."""
    return list(
        db.scalars(select(AnomalyFlatRunVersion).order_by(AnomalyFlatRunVersion.version_no))
    )


def flat_run_version(db: Session, version_id: int) -> AnomalyFlatRunVersion | None:
    return db.get(AnomalyFlatRunVersion, version_id)


def lock_flat_run_changes(db: Session) -> None:
    """Serialise concurrent changes with an advisory lock (released at commit/rollback). Chosen over FOR UPDATE so the
    runtime role needs no UPDATE privilege on an immutable table."""
    db.execute(select(func.pg_advisory_xact_lock(FLAT_RUN_LOCK_KEY)))
