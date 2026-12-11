"""B1 (U-5, U-10): administration of the one global, versioned grace period. SUPER_ADMIN only for every change; reads need
schedules:read. The pure decisions live in app.shared.grace; the database trigger (0026) is the backstop. Each change writes its
audit row in the same transaction. The clock is the database clock (the same one the entry rules use), never the client's."""

from datetime import datetime

from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.exceptions import NotFound
from app.core.permissions import Perm, Principal
from app.features.audit import service as audit
from app.features.data_entry import service as entry_service
from app.features.operational_schedules.models import OperationalGraceVersion
from app.features.schedules import repository as repo
from app.features.schedules import rules
from app.features.schedules.rules import CodedConflict, CodedInvalid
from app.features.schedules.schemas import GraceOverview, GraceVersionCreate, GraceVersionOut
from app.shared.db import translate_db_errors
from app.shared.grace import GraceVersion, grace_in_force, may_cancel, new_version_problem
from app.shared.operational_time import GRACE_MAX_MINUTES, GRACE_MIN_MINUTES, GRACE_MINUTES

_INVALID = {
    "grace_out_of_range",
    "effective_in_past",
}  # 422: the request itself is wrong; the others are 409: it clashes with state


def to_pure(v: OperationalGraceVersion) -> GraceVersion:
    return GraceVersion(
        version_no=v.version_no, effective_from=v.effective_from, grace_minutes=v.grace_minutes
    )


def _out(
    v: OperationalGraceVersion, current_no: int, now: datetime, first_no: int
) -> GraceVersionOut:
    state = (
        "SCHEDULED"
        if v.effective_from > now
        else "CURRENT"
        if v.version_no == current_no
        else "HISTORICAL"
    )
    return GraceVersionOut(
        id=v.id,
        version_no=v.version_no,
        grace_minutes=v.grace_minutes,
        effective_from=v.effective_from,
        reason=v.reason,
        created_by=v.created_by,
        created_at=v.created_at,
        state=state,
        cancellable=may_cancel(to_pure(v), now, first_no),
    )


def overview(db: Session, p: Principal) -> GraceOverview:
    p.require(Perm.SCHEDULES_READ)
    now = entry_service.server_now(db)
    rows = repo.grace_versions(db)
    current = grace_in_force([to_pure(v) for v in rows], now)
    first_no = rows[0].version_no
    outs = [_out(v, current.version_no, now, first_no) for v in rows]
    return GraceOverview(
        server_time=now,
        minimum=GRACE_MIN_MINUTES,
        maximum=GRACE_MAX_MINUTES,
        default=GRACE_MINUTES,
        current=next(o for o in outs if o.version_no == current.version_no),
        versions=outs,
    )


def create_version(
    db: Session, ctx: RequestContext, p: Principal, body: GraceVersionCreate
) -> GraceVersionOut:
    rules.require_manage(p)
    repo.lock_grace_changes(db)  # concurrent changes queue here, so each sees the previous one
    now = entry_service.server_now(db)
    rows = repo.grace_versions(db)
    problem = new_version_problem(
        [to_pure(v) for v in rows], body.grace_minutes, body.effective_from, now
    )
    if problem:
        code, message = problem
        raise (CodedInvalid if code in _INVALID else CodedConflict)(code, message)
    obj = OperationalGraceVersion(
        version_no=rows[-1].version_no + 1,
        grace_minutes=body.grace_minutes,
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
        action="grace_version.create",
        entity_type="operational_grace_version",
        entity_id=obj.id,
        new=audit.snapshot(obj),
    )
    db.commit()
    current = grace_in_force([to_pure(v) for v in rows], now)
    return _out(obj, current.version_no, now, rows[0].version_no)


def cancel_version(db: Session, ctx: RequestContext, p: Principal, version_id: int) -> None:
    rules.require_manage(p)
    repo.lock_grace_changes(db)
    now = entry_service.server_now(db)
    obj = repo.grace_version(db, version_id)
    if obj is None:
        raise NotFound("Grace version not found")
    first_no = repo.grace_versions(db)[0].version_no
    if not may_cancel(to_pure(obj), now, first_no):
        raise CodedConflict(
            "grace_version_in_force",
            "Only a grace version that has not taken effect yet can be cancelled "
            "(the baseline and any effective version are history)",
        )
    old = audit.snapshot(obj)
    with translate_db_errors():
        db.delete(obj)
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="grace_version.cancel",
        entity_type="operational_grace_version",
        entity_id=version_id,
        old=old,
    )
    db.commit()
