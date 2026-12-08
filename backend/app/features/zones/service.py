from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.exceptions import Invalid, NotFound
from app.core.permissions import Principal
from app.features.audit import service as audit
from app.features.zones import repository as repo
from app.features.zones.models import Zone
from app.features.zones.schemas import ZoneCreate, ZoneUpdate
from app.shared.db import translate_db_errors
from app.shared.pagination import PageParams, paginate


def list_zones(db: Session, p: Principal, params: PageParams) -> tuple[list[Zone], int]:
    p.scope.ensure_visible()
    rows, total = paginate(db, repo.scoped(p.scope), params)
    return [r[0] for r in rows], total


def get_zone(db: Session, p: Principal, zone_id: int) -> Zone:
    p.scope.ensure_visible()
    zone = repo.get(db, p.scope, zone_id)
    if zone is None:
        raise NotFound("Zone not found")
    return zone


def create_zone(db: Session, ctx: RequestContext, p: Principal, body: ZoneCreate) -> Zone:
    zone = Zone(code=body.code.strip(), name=body.name.strip())
    with translate_db_errors():
        db.add(zone)
        db.flush()
    audit.record(db, ctx, actor_user_id=p.user_id, action="zone.create", entity_type="zone",
                 entity_id=zone.id, new=audit.snapshot(zone))
    db.commit()
    return zone


def update_zone(db: Session, ctx: RequestContext, p: Principal, zone_id: int, body: ZoneUpdate) -> Zone:
    zone = get_zone(db, p, zone_id)
    changes = body.model_dump(exclude_unset=True)
    if any(v is None for v in changes.values()):
        raise Invalid("code and name cannot be null")
    old = audit.snapshot(zone)
    for k, v in changes.items():
        setattr(zone, k, v.strip())
    with translate_db_errors():
        db.flush()
    audit.record(db, ctx, actor_user_id=p.user_id, action="zone.update", entity_type="zone",
                 entity_id=zone.id, old=old, new=audit.snapshot(zone))
    db.commit()
    return zone


def delete_zone(db: Session, ctx: RequestContext, p: Principal, zone_id: int) -> None:
    zone = get_zone(db, p, zone_id)
    old = audit.snapshot(zone)
    with translate_db_errors():
        db.delete(zone)
        db.flush()  # RESTRICT FK rejects zones that still have PBS organizations
    audit.record(db, ctx, actor_user_id=p.user_id, action="zone.delete", entity_type="zone",
                 entity_id=zone_id, old=old)
    db.commit()
