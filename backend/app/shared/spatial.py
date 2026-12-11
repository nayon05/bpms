"""G3 (HTTP and SQL part; the pure parsing lives in app.shared.near): server-side 'near a point' filtering for PBS offices and grid sites (PostGIS ST_DWithin on geography, i.e. metres).

Pure parsing/validation plus two SQL expression builders. A feature without a point never matches (its location is unknown;
it is never guessed). Distance is straight-line and says nothing about electrical connectivity.
"""

from typing import Annotated, Any

from fastapi import Depends, Query
from geoalchemy2 import Geography
from sqlalchemy import cast, func

from app.core.exceptions import Invalid
from app.shared.geo import point_expr
from app.shared.near import Near, parse_near


def near_params(
    near_lat: Annotated[float | None, Query()] = None,
    near_lon: Annotated[float | None, Query()] = None,
    radius_km: Annotated[float | None, Query()] = None,
) -> Near | None:
    try:
        return parse_near(near_lat, near_lon, radius_km)
    except ValueError as exc:
        raise Invalid(str(exc)) from exc


NearFilter = Annotated[Near | None, Depends(near_params)]


def _geog(column: Any) -> Any:
    return cast(column, Geography)


def within(column: Any, near: Near) -> Any:
    return func.ST_DWithin(_geog(column), _geog(point_expr(near.lat, near.lon)), near.meters)


def distance(column: Any, near: Near) -> Any:
    return func.ST_Distance(_geog(column), _geog(point_expr(near.lat, near.lon)))
