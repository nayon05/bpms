from typing import Any

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.exceptions import Invalid, NotFound
from app.core.permissions import Principal
from app.features.audit import service as audit
from app.features.pbs import repository as repo
from app.features.pbs.models import Pbs
from app.features.pbs.schemas import PbsCreate, PbsOut, PbsUpdate
from app.shared import spatial
from app.shared.db import translate_db_errors
from app.shared.geo import apply_geography
from app.shared.like import ESCAPE, contains_pattern
from app.shared.near import Near
from app.shared.pagination import PageParams, paginate

_GEO = {"office_point", "service_area"}
_PLAIN_REQUIRED = {"zone_id", "code", "name", "is_active"}


def list_pbs(
    db: Session,
    p: Principal,
    params: PageParams,
    zone_id: int | None,
    near: Near | None = None,
    *,
    q: str | None = None,
    is_active: bool | None = None,
) -> tuple[list[PbsOut], int]:
    """PBS the caller may see. Filters combine (AND) and apply in the database before paging. `q`: case-insensitive substring of
    the code, name or district (a NULL district never matches); LIKE wildcards in it are literal."""
    p.scope.ensure_visible()
    stmt = repo.scoped(p.scope)
    if zone_id is not None:
        stmt = stmt.where(Pbs.zone_id == zone_id)
    if is_active is not None:
        stmt = stmt.where(Pbs.is_active.is_(is_active))
    if q and q.strip():
        like = contains_pattern(q)
        stmt = stmt.where(
            or_(
                *(
                    func.lower(c).like(like, escape=ESCAPE)
                    for c in (Pbs.code, Pbs.name, Pbs.district)
                )
            )
        )
    if near is not None:
        stmt = (
            stmt.where(spatial.within(Pbs.office_point, near))
            .order_by(None)
            .order_by(spatial.distance(Pbs.office_point, near), Pbs.id)
        )
    rows, total = paginate(db, stmt, params)
    return [repo.to_out(r) for r in rows], total


def get_pbs(db: Session, p: Principal, pbs_id: int) -> PbsOut:
    p.scope.ensure_visible()
    row = repo.get_row(db, p.scope, pbs_id)
    if row is None:
        raise NotFound("PBS not found")
    return repo.to_out(row)


def create_pbs(db: Session, ctx: RequestContext, p: Principal, body: PbsCreate) -> PbsOut:
    data = body.model_dump()
    geo = {k: data.pop(k) for k in ("latitude", "longitude", "service_area")}
    obj = Pbs(**data)
    apply_geography(
        obj, geo, point_attr="office_point", area_attr="service_area", area_key="service_area"
    )
    with translate_db_errors():
        db.add(obj)
        db.flush()
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="pbs.create",
        entity_type="pbs",
        entity_id=obj.id,
        new={
            **audit.snapshot(obj, _GEO),
            "latitude": geo["latitude"],
            "longitude": geo["longitude"],
            "has_service_area": geo["service_area"] is not None,
        },
    )
    db.commit()
    return get_pbs(db, p, obj.id)


def update_pbs(
    db: Session, ctx: RequestContext, p: Principal, pbs_id: int, body: PbsUpdate
) -> PbsOut:
    get_pbs(db, p, pbs_id)  # scope check -> 404
    obj = db.get(Pbs, pbs_id, with_for_update=True)
    changes = body.model_dump(exclude_unset=True)
    if any(changes.get(k, 0) is None for k in _PLAIN_REQUIRED):
        raise Invalid("zone_id, code, name and is_active cannot be null")
    geo: dict[str, Any] = {
        k: changes.pop(k) for k in ("latitude", "longitude", "service_area") if k in changes
    }
    old = audit.snapshot(obj, _GEO)
    for k, v in changes.items():
        setattr(obj, k, v)
    apply_geography(
        obj, geo, point_attr="office_point", area_attr="service_area", area_key="service_area"
    )
    with translate_db_errors():
        db.flush()  # the DB trigger rejects a Zone change once the PBS has measurements
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="pbs.update",
        entity_type="pbs",
        entity_id=pbs_id,
        old=old,
        new={**audit.snapshot(obj, _GEO), **{f"geo_{k}": v is not None for k, v in geo.items()}},
    )
    db.commit()
    return get_pbs(db, p, pbs_id)


def delete_pbs(db: Session, ctx: RequestContext, p: Principal, pbs_id: int) -> None:
    get_pbs(db, p, pbs_id)
    obj = db.get(Pbs, pbs_id, with_for_update=True)
    old = audit.snapshot(obj, _GEO)
    with translate_db_errors():
        db.delete(obj)
        db.flush()  # RESTRICT FKs: users, assignments
    audit.record(
        db,
        ctx,
        actor_user_id=p.user_id,
        action="pbs.delete",
        entity_type="pbs",
        entity_id=pbs_id,
        old=old,
    )
    db.commit()
