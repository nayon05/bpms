from datetime import UTC, date, datetime

from sqlalchemy import Date, cast, func
from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.exceptions import Conflict, NotFound
from app.core.permissions import Perm, Principal
from app.features.anomalies import repository as repo
from app.features.anomalies.models import AnomalyDetection as A
from app.features.anomalies.rules import can_review
from app.features.anomalies.schemas import ReviewRequest
from app.features.audit import service as audit
from app.shared.pagination import PageParams, paginate


def list_anomalies(
    db: Session,
    p: Principal,
    params: PageParams,
    tz: str,
    *,
    pbs_id: int | None,
    feeder_id: int | None,
    status: str | None,
    rule: str | None,
    measure: str | None,
    date_from: date | None,
    date_to: date | None,
) -> tuple[list[A], int]:
    p.scope.ensure_visible()
    stmt = repo.scoped(p.scope)
    if pbs_id is not None:  # none chosen: every readable PBS (repo.scoped, D-04)
        stmt = stmt.where(
            A.pbs_id == p.scope.restrict_pbs_id(pbs_id)
        )  # a client filter can never widen the scope
    if feeder_id is not None:
        stmt = stmt.where(A.feeder_id == feeder_id)
    for column, value in ((A.status, status), (A.rule, rule), (A.measure, measure)):
        if value is not None:
            stmt = stmt.where(column == value)
    local_day = cast(func.timezone(tz, A.ts_start), Date)  # the business day of the flagged slot
    if date_from is not None:
        stmt = stmt.where(local_day >= date_from)
    if date_to is not None:
        stmt = stmt.where(local_day <= date_to)
    rows, total = paginate(db, stmt, params)
    return [r[0] for r in rows], total


def get_anomaly(db: Session, p: Principal, anomaly_id: int) -> A:
    p.scope.ensure_visible()
    obj = repo.get(db, p.scope, anomaly_id)
    if obj is None:
        raise NotFound(
            "Anomaly not found"
        )  # also for another PBS's flag: existence is not revealed
    return obj


def review_anomaly(
    db: Session, ctx: RequestContext, p: Principal, anomaly_id: int, body: ReviewRequest
) -> A:
    p.require(Perm.ANOMALIES_REVIEW)
    p.scope.ensure_visible()
    obj = repo.get(db, p.scope, anomaly_id, for_update=True)
    if obj is None:
        raise NotFound("Anomaly not found")
    if not can_review(obj.status):
        raise Conflict(f"This flag was already reviewed ({obj.status})")
    old = {"status": obj.status}
    obj.status, obj.reviewed_by, obj.reviewed_at = body.status, p.user_id, datetime.now(UTC)
    obj.review_note = body.note
    db.flush()
    db.refresh(obj)
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="anomaly.review",
        entity_type="anomaly_detection",
        entity_id=obj.id,
        old=old,
        new={"status": obj.status, "note": obj.review_note},
    )
    db.commit()
    return obj
