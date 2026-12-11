from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.exceptions import Invalid, NotFound
from app.core.permissions import Principal
from app.features.audit import service as audit
from app.features.grids import repository as repo
from app.features.grids.models import Grid
from app.features.grids.schemas import GridCreate, GridOut, GridUpdate
from app.shared import spatial
from app.shared.db import translate_db_errors
from app.shared.geo import apply_geography
from app.shared.like import ESCAPE, contains_pattern
from app.shared.near import Near
from app.shared.pagination import PageParams, paginate

_GEO = {"site_point", "site_boundary"}
_GEO_KEYS = ("latitude", "longitude", "site_boundary")


def list_grids(
    db: Session, p: Principal, params: PageParams, near: Near | None = None, *, q: str | None = None
) -> tuple[list[GridOut], int]:
    """Grids the caller may see. `q`: case-insensitive substring of the code, name or district (a NULL district never matches),
    applied in the database before paging; LIKE wildcards in it are literal. Combines with `near`."""
    p.scope.ensure_visible()
    stmt = repo.scoped(p.scope)
    if q and q.strip():
        like = contains_pattern(q)
        stmt = stmt.where(
            or_(
                *(
                    func.lower(c).like(like, escape=ESCAPE)
                    for c in (Grid.code, Grid.name, Grid.district)
                )
            )
        )
    if near is not None:
        stmt = (
            stmt.where(spatial.within(Grid.site_point, near))
            .order_by(None)
            .order_by(spatial.distance(Grid.site_point, near), Grid.id)
        )
    rows, total = paginate(db, stmt, params)
    return [repo.to_out(r) for r in rows], total


def get_grid(db: Session, p: Principal, grid_id: int) -> GridOut:
    p.scope.ensure_visible()
    row = repo.get_row(db, p.scope, grid_id)
    if row is None:
        raise NotFound("Grid not found")
    return repo.to_out(row)


def create_grid(db: Session, ctx: RequestContext, p: Principal, body: GridCreate) -> GridOut:
    data = body.model_dump()
    geo = {k: data.pop(k) for k in _GEO_KEYS}
    obj = Grid(**data)
    apply_geography(
        obj, geo, point_attr="site_point", area_attr="site_boundary", area_key="site_boundary"
    )
    with translate_db_errors():
        db.add(obj)
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="grid.create",
        entity_type="grid",
        entity_id=obj.id,
        new={
            **audit.snapshot(obj, _GEO),
            "latitude": geo["latitude"],
            "longitude": geo["longitude"],
            "has_site_boundary": geo["site_boundary"] is not None,
        },
    )
    db.commit()
    return get_grid(db, p, obj.id)


def update_grid(
    db: Session, ctx: RequestContext, p: Principal, grid_id: int, body: GridUpdate
) -> GridOut:
    get_grid(db, p, grid_id)
    obj = db.get(Grid, grid_id, with_for_update=True)
    changes = body.model_dump(exclude_unset=True)
    if any(changes.get(k, 0) is None for k in ("code", "name", "is_active")):
        raise Invalid("code, name and is_active cannot be null")
    geo = {k: changes.pop(k) for k in _GEO_KEYS if k in changes}
    old = audit.snapshot(obj, _GEO)
    for k, v in changes.items():
        setattr(obj, k, v)
    apply_geography(
        obj, geo, point_attr="site_point", area_attr="site_boundary", area_key="site_boundary"
    )
    with translate_db_errors():
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="grid.update",
        entity_type="grid",
        entity_id=grid_id,
        old=old,
        new={**audit.snapshot(obj, _GEO), **{f"geo_{k}": v is not None for k, v in geo.items()}},
    )
    db.commit()
    return get_grid(db, p, grid_id)


def delete_grid(db: Session, ctx: RequestContext, p: Principal, grid_id: int) -> None:
    get_grid(db, p, grid_id)
    obj = db.get(Grid, grid_id, with_for_update=True)
    old = audit.snapshot(obj, _GEO)
    with translate_db_errors():
        db.delete(obj)
        db.flush()  # RESTRICT FK: grids that still have feeders cannot be deleted
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="grid.delete",
        entity_type="grid",
        entity_id=grid_id,
        old=old,
    )
    db.commit()
