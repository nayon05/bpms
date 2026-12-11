from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.permissions import Scope, ScopeKind
from app.features.pbs.models import Pbs
from app.features.pbs.schemas import PbsOut
from app.shared.geo import parse_geojson


def scoped(scope: Scope) -> Select:  # type: ignore[type-arg]
    stmt = select(
        Pbs,
        func.ST_Y(Pbs.office_point).label("latitude"),
        func.ST_X(Pbs.office_point).label("longitude"),
        func.ST_AsGeoJSON(Pbs.service_area).label("service_area_geojson"),
    ).order_by(Pbs.code)
    if scope.kind is not ScopeKind.ALL:
        stmt = stmt.where(Pbs.id.in_(scope.readable_pbs_ids))
    return stmt


def to_out(row) -> PbsOut:  # type: ignore[no-untyped-def]
    p = row[0]
    return PbsOut(
        id=p.id,
        zone_id=p.zone_id,
        code=p.code,
        name=p.name,
        address_line=p.address_line,
        division=p.division,
        district=p.district,
        upazila=p.upazila,
        postal_code=p.postal_code,
        contact_phone=p.contact_phone,
        contact_email=p.contact_email,
        latitude=row.latitude,
        longitude=row.longitude,
        service_area=parse_geojson(row.service_area_geojson),
        is_active=p.is_active,
    )


def get_row(db: Session, scope: Scope, pbs_id: int):  # type: ignore[no-untyped-def]
    return db.execute(scoped(scope).where(Pbs.id == pbs_id)).first()
