from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.permissions import Scope, ScopeKind
from app.features.feeders.models import Feeder
from app.features.grids.models import Grid
from app.features.grids.schemas import GridOut
from app.features.network_assignments.models import FeederPbsAssignment
from app.shared.geo import parse_geojson


def scoped(scope: Scope) -> Select:  # type: ignore[type-arg]
    """PBS-scoped users see only grids that contain at least one feeder ever assigned to their PBS."""
    stmt = select(
        Grid,
        func.ST_Y(Grid.site_point).label("latitude"),
        func.ST_X(Grid.site_point).label("longitude"),
        func.ST_AsGeoJSON(Grid.site_boundary).label("boundary_geojson"),
    ).order_by(Grid.code)
    if scope.kind is not ScopeKind.ALL:
        visible = (
            select(Feeder.grid_id)
            .join(FeederPbsAssignment, FeederPbsAssignment.feeder_id == Feeder.id)
            .where(FeederPbsAssignment.pbs_id.in_(scope.readable_pbs_ids))
        )
        stmt = stmt.where(Grid.id.in_(visible))
    return stmt


def to_out(row) -> GridOut:  # type: ignore[no-untyped-def]
    g = row[0]
    return GridOut(
        id=g.id,
        code=g.code,
        name=g.name,
        address_line=g.address_line,
        division=g.division,
        district=g.district,
        upazila=g.upazila,
        elevation_m=g.elevation_m,
        latitude=row.latitude,
        longitude=row.longitude,
        site_boundary=parse_geojson(row.boundary_geojson),
        is_active=g.is_active,
    )


def get_row(db: Session, scope: Scope, grid_id: int):  # type: ignore[no-untyped-def]
    return db.execute(scoped(scope).where(Grid.id == grid_id)).first()
