"""U-8: administration of the one global, versioned FLAT_RUN threshold. Every read and change needs anomalies:configure AND the
SUPER_ADMIN role. The pure decisions live in app.shared.flat_run_config; the database trigger (0029) is the backstop. Each
change writes its audit row in the same transaction. The clock is the database clock (the same one the entry rules use)."""

from datetime import datetime

from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.exceptions import NotFound
from app.core.permissions import Principal
from app.features.anomalies import repository as repo
from app.features.anomalies.models import AnomalyFlatRunVersion
from app.features.anomalies.rules import CodedConflict, CodedInvalid, require_configure
from app.features.anomalies.schemas import FlatRunOverview, FlatRunVersionCreate, FlatRunVersionOut
from app.features.audit import service as audit
from app.features.data_entry import service as entry_service
from app.shared.db import translate_db_errors
from app.shared.flat_run_config import (
    FLAT_RUN_DEFAULT_MINUTES,
    FLAT_RUN_MAX_MINUTES,
    FLAT_RUN_MIN_MINUTES,
    FlatRunVersion,
    may_cancel,
    new_version_problem,
    version_in_force,
)

_INVALID = {
    "threshold_out_of_range",
    "effective_in_past",
}  # 422: the request itself is wrong; the others are 409


def to_pure(v: AnomalyFlatRunVersion) -> FlatRunVersion:
    return FlatRunVersion(
        version_no=v.version_no,
        effective_from=v.effective_from,
        threshold_minutes=v.threshold_minutes,
    )


def _out(
    v: AnomalyFlatRunVersion, current_no: int, now: datetime, first_no: int
) -> FlatRunVersionOut:
    state = (
        "SCHEDULED"
        if v.effective_from > now
        else "CURRENT"
        if v.version_no == current_no
        else "HISTORICAL"
    )
    return FlatRunVersionOut(
        id=v.id,
        version_no=v.version_no,
        threshold_minutes=v.threshold_minutes,
        effective_from=v.effective_from,
        reason=v.reason,
        created_by=v.created_by,
        created_at=v.created_at,
        state=state,
        cancellable=may_cancel(to_pure(v), now, first_no),
    )


def in_force(db: Session, instant: datetime) -> FlatRunVersion:
    """The version a scan at `instant` must use (worker; no principal: it is not an HTTP request)."""
    return version_in_force([to_pure(v) for v in repo.flat_run_versions(db)], instant)


def overview(db: Session, p: Principal) -> FlatRunOverview:
    require_configure(p)
    now = entry_service.server_now(db)
    rows = repo.flat_run_versions(db)
    current = version_in_force([to_pure(v) for v in rows], now)
    first_no = rows[0].version_no
    outs = [_out(v, current.version_no, now, first_no) for v in rows]
    return FlatRunOverview(
        server_time=now,
        minimum=FLAT_RUN_MIN_MINUTES,
        maximum=FLAT_RUN_MAX_MINUTES,
        default=FLAT_RUN_DEFAULT_MINUTES,
        current=next(o for o in outs if o.version_no == current.version_no),
        versions=outs,
    )


def create_version(
    db: Session, ctx: RequestContext, p: Principal, body: FlatRunVersionCreate
) -> FlatRunVersionOut:
    require_configure(p)
    repo.lock_flat_run_changes(db)  # concurrent changes queue here, so each sees the previous one
    now = entry_service.server_now(db)
    rows = repo.flat_run_versions(db)
    problem = new_version_problem(
        [to_pure(v) for v in rows], body.threshold_minutes, body.effective_from, now
    )
    if problem:
        code, message = problem
        raise (CodedInvalid if code in _INVALID else CodedConflict)(code, message)
    obj = AnomalyFlatRunVersion(
        version_no=rows[-1].version_no + 1,
        threshold_minutes=body.threshold_minutes,
        effective_from=body.effective_from,
        reason=body.reason.strip(),
        created_by=p.user_id,
    )
    with translate_db_errors():
        db.add(obj)
        db.flush()  # the trigger and the unique constraints are the backstop
    db.refresh(obj)
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="flat_run_version.create",
        entity_type="anomaly_flat_run_version",
        entity_id=obj.id,
        new=audit.snapshot(obj),
    )
    db.commit()
    current = version_in_force([to_pure(v) for v in rows], now)
    return _out(obj, current.version_no, now, rows[0].version_no)


def cancel_version(db: Session, ctx: RequestContext, p: Principal, version_id: int) -> None:
    require_configure(p)
    repo.lock_flat_run_changes(db)
    now = entry_service.server_now(db)
    obj = repo.flat_run_version(db, version_id)
    if obj is None:
        raise NotFound("Flat-run threshold version not found")
    first_no = repo.flat_run_versions(db)[0].version_no
    if not may_cancel(to_pure(obj), now, first_no):
        raise CodedConflict(
            "flat_run_version_in_force",
            "Only a threshold version that has not taken effect yet can be "
            "cancelled (the baseline and any effective version are history)",
        )
    old = audit.snapshot(obj)
    with translate_db_errors():
        db.delete(obj)
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="flat_run_version.cancel",
        entity_type="anomaly_flat_run_version",
        entity_id=version_id,
        old=old,
    )
    db.commit()
