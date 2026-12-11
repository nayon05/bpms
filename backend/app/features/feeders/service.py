from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.exceptions import Invalid, NotFound
from app.core.permissions import Principal
from app.features.audit import service as audit
from app.features.feeders import repository as repo
from app.features.feeders.models import Feeder
from app.features.feeders.schemas import FeederCreate, FeederUpdate
from app.shared.db import translate_db_errors
from app.shared.like import ESCAPE, contains_pattern
from app.shared.pagination import PageParams, paginate


def list_feeders(
    db: Session,
    p: Principal,
    params: PageParams,
    grid_id: int | None,
    *,
    q: str | None = None,
    is_active: bool | None = None,
) -> tuple[list[Feeder], int]:
    """Feeders the caller may see. Filters combine (AND) and apply in the database before paging. `q`: case-insensitive
    substring of the code or name; LIKE wildcards in it are literal."""
    p.scope.ensure_visible()
    stmt = repo.scoped(p.scope)
    if grid_id is not None:
        stmt = stmt.where(Feeder.grid_id == grid_id)
    if is_active is not None:
        stmt = stmt.where(Feeder.is_active.is_(is_active))
    if q and q.strip():
        like = contains_pattern(q)
        stmt = stmt.where(
            or_(
                func.lower(Feeder.code).like(like, escape=ESCAPE),
                func.lower(Feeder.name).like(like, escape=ESCAPE),
            )
        )
    rows, total = paginate(db, stmt, params)
    return [r[0] for r in rows], total


def get_feeder(db: Session, p: Principal, feeder_id: int) -> Feeder:
    p.scope.ensure_visible()
    obj = repo.get(db, p.scope, feeder_id)
    if obj is None:
        raise NotFound("Feeder not found")
    return obj


def create_feeder(db: Session, ctx: RequestContext, p: Principal, body: FeederCreate) -> Feeder:
    obj = Feeder(grid_id=body.grid_id, code=body.code.strip(), name=body.name.strip())
    with translate_db_errors():
        db.add(obj)
        db.flush()  # grid_id FK rejects unknown grids
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="feeder.create",
        entity_type="feeder",
        entity_id=obj.id,
        new=audit.snapshot(obj),
    )
    db.commit()
    return obj


def update_feeder(
    db: Session, ctx: RequestContext, p: Principal, feeder_id: int, body: FeederUpdate
) -> Feeder:
    obj = get_feeder(db, p, feeder_id)
    changes = body.model_dump(exclude_unset=True)
    if any(v is None for v in changes.values()):
        raise Invalid("code, name and is_active cannot be null")
    old = audit.snapshot(obj)
    for k, v in changes.items():
        setattr(obj, k, v.strip() if isinstance(v, str) else v)
    with translate_db_errors():
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="feeder.update",
        entity_type="feeder",
        entity_id=feeder_id,
        old=old,
        new=audit.snapshot(obj),
    )
    db.commit()
    return obj


def delete_feeder(db: Session, ctx: RequestContext, p: Principal, feeder_id: int) -> None:
    obj = get_feeder(db, p, feeder_id)
    old = audit.snapshot(obj)
    with translate_db_errors():
        db.delete(obj)
        db.flush()  # RESTRICT FK: feeders with assignments (history) cannot be deleted
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="feeder.delete",
        entity_type="feeder",
        entity_id=feeder_id,
        old=old,
    )
    db.commit()
