from datetime import date

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.exceptions import Invalid, NotFound
from app.core.permissions import Principal
from app.features.audit import service as audit
from app.features.feeders.models import Feeder
from app.features.grids.models import Grid
from app.features.network_assignments import repository as repo
from app.features.network_assignments.models import FeederPbsAssignment as A
from app.features.network_assignments.planning import AssignmentView, plan_reassignment
from app.features.network_assignments.schemas import (
    AssignmentCreate,
    AssignmentUpdate,
    ReassignRequest,
)
from app.features.pbs.models import Pbs
from app.shared.db import translate_db_errors
from app.shared.like import ESCAPE, contains_pattern
from app.shared.pagination import PageParams, paginate


def list_assignments(
    db: Session,
    p: Principal,
    params: PageParams,
    feeder_id: int | None,
    pbs_id: int | None,
    as_of: date | None,
    *,
    grid_id: int | None = None,
    q: str | None = None,
) -> tuple[list[A], int]:
    """Assignments the caller may see. Filters combine (AND) before paging. `q` matches (case-insensitive substring, LIKE
    wildcards literal) the feeder's code or name, its grid's code, or the PBS's code or name. Feeder, grid and PBS conditions
    are IN-subqueries, never joins, so each assignment appears at most once and the ordering is unchanged."""
    p.scope.ensure_visible()
    stmt = repo.scoped(p.scope)
    if grid_id is not None:
        stmt = stmt.where(A.feeder_id.in_(select(Feeder.id).where(Feeder.grid_id == grid_id)))
    if q and q.strip():
        like = contains_pattern(q)
        feeder_match = (
            select(Feeder.id)
            .join(Grid, Grid.id == Feeder.grid_id)
            .where(
                or_(
                    func.lower(Feeder.code).like(like, escape=ESCAPE),
                    func.lower(Feeder.name).like(like, escape=ESCAPE),
                    func.lower(Grid.code).like(like, escape=ESCAPE),
                )
            )
        )
        pbs_match = select(Pbs.id).where(
            or_(
                func.lower(Pbs.code).like(like, escape=ESCAPE),
                func.lower(Pbs.name).like(like, escape=ESCAPE),
            )
        )
        stmt = stmt.where(or_(A.feeder_id.in_(feeder_match), A.pbs_id.in_(pbs_match)))
    if feeder_id is not None:
        stmt = stmt.where(A.feeder_id == feeder_id)
    if pbs_id is not None:
        stmt = stmt.where(A.pbs_id == p.scope.restrict_pbs_id(pbs_id))
    if as_of is not None:
        stmt = repo.filter_as_of(stmt, as_of)
    rows, total = paginate(db, stmt, params)
    return [r[0] for r in rows], total


def get_assignment(db: Session, p: Principal, assignment_id: int) -> A:
    p.scope.ensure_visible()
    obj = repo.get(db, p.scope, assignment_id)
    if obj is None:
        raise NotFound("Assignment not found")
    return obj


def _require_feeder_and_pbs(db: Session, feeder_id: int, pbs_id: int) -> None:
    if db.get(Feeder, feeder_id) is None:
        raise NotFound("Feeder not found")
    if db.get(Pbs, pbs_id) is None:
        raise NotFound("PBS not found")


def create_assignment(db: Session, ctx: RequestContext, p: Principal, body: AssignmentCreate) -> A:
    _require_feeder_and_pbs(db, body.feeder_id, body.pbs_id)
    obj = A(
        feeder_id=body.feeder_id,
        pbs_id=body.pbs_id,
        effective_from=body.effective_from,
        effective_to=body.effective_to,
        created_by=p.user_id,
        updated_by=p.user_id,
    )
    with translate_db_errors():
        db.add(obj)
        db.flush()  # exclusion constraint rejects overlap for the same feeder
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="assignment.create",
        entity_type="feeder_pbs_assignment",
        entity_id=obj.id,
        new=audit.snapshot(obj),
    )
    db.commit()
    return obj


def update_assignment(
    db: Session, ctx: RequestContext, p: Principal, assignment_id: int, body: AssignmentUpdate
) -> A:
    get_assignment(db, p, assignment_id)
    obj = db.get(A, assignment_id, with_for_update=True)
    if obj is None:  # get_assignment() above already proved it exists; this is a race with a delete
        raise NotFound("Assignment not found")
    changes = body.model_dump(exclude_unset=True)
    if changes.get("effective_from", 0) is None:
        raise Invalid("effective_from cannot be null")
    old = audit.snapshot(obj)
    for k, v in changes.items():
        setattr(obj, k, v)
    if obj.effective_to is not None and obj.effective_to < obj.effective_from:
        raise Invalid("effective_to must not be before effective_from")
    obj.updated_by = p.user_id
    with translate_db_errors():
        db.flush()  # triggers reject ranges that would exclude existing measurements; GiST rejects overlap
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="assignment.update",
        entity_type="feeder_pbs_assignment",
        entity_id=assignment_id,
        old=old,
        new=audit.snapshot(obj),
    )
    db.commit()
    return obj


def delete_assignment(db: Session, ctx: RequestContext, p: Principal, assignment_id: int) -> None:
    get_assignment(db, p, assignment_id)
    obj = db.get(A, assignment_id, with_for_update=True)
    old = audit.snapshot(obj)
    with translate_db_errors():
        db.delete(obj)
        db.flush()  # trigger + RESTRICT FK: assignments with measurements are never deleted
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="assignment.delete",
        entity_type="feeder_pbs_assignment",
        entity_id=assignment_id,
        old=old,
    )
    db.commit()


def reassign_feeder(db: Session, ctx: RequestContext, p: Principal, body: ReassignRequest) -> A:
    """Move a feeder to another PBS from `effective_from`, in ONE transaction.

    The feeder row is locked so concurrent reassignments serialize. The covering assignment is
    shortened to end the day before; history is preserved and never rewritten.
    """
    feeder = db.scalars(select(Feeder).where(Feeder.id == body.feeder_id).with_for_update()).first()
    if feeder is None:
        raise NotFound("Feeder not found")
    if db.get(Pbs, body.pbs_id) is None:
        raise NotFound("PBS not found")
    existing = repo.for_feeder_locked(db, body.feeder_id)
    plan = plan_reassignment(
        [AssignmentView(a.id, a.pbs_id, a.effective_from, a.effective_to) for a in existing],
        body.pbs_id,
        body.effective_from,
        body.effective_to,
    )
    old_snapshot = None
    with translate_db_errors():
        if plan.truncate_id is not None:
            current = next(a for a in existing if a.id == plan.truncate_id)
            old_snapshot = audit.snapshot(current)
            current.effective_to = plan.truncate_to
            current.updated_by = p.user_id
            db.flush()  # must precede the insert: the exclusion constraint is checked per statement
        new = A(
            feeder_id=body.feeder_id,
            pbs_id=body.pbs_id,
            effective_from=plan.new_from,
            effective_to=plan.new_to,
            created_by=p.user_id,
            updated_by=p.user_id,
        )
        db.add(new)
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="assignment.reassign",
        entity_type="feeder",
        entity_id=body.feeder_id,
        old=old_snapshot,
        new={"new_assignment": audit.snapshot(new), "reason": body.reason},
    )
    db.commit()
    return new
