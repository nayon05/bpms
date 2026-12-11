"""Geography helpers. One authoritative geometry column per feature; lat/lon are derived on read."""

import json
from typing import Any

from sqlalchemy import func

POINT_KEYS = ("latitude", "longitude")


def point_expr(lat: float, lon: float) -> Any:
    return func.ST_SetSRID(func.ST_MakePoint(lon, lat), 4326)


def multipolygon_expr(geojson: dict[str, Any]) -> Any:
    return func.ST_Multi(func.ST_SetSRID(func.ST_GeomFromGeoJSON(json.dumps(geojson)), 4326))


def apply_geography(
    obj: Any, data: dict[str, Any], *, point_attr: str, area_attr: str, area_key: str
) -> None:
    """Apply only the geography keys present in `data` (PATCH semantics; null clears)."""
    if "latitude" in data or "longitude" in data:
        lat, lon = data.get("latitude"), data.get("longitude")
        setattr(obj, point_attr, None if lat is None or lon is None else point_expr(lat, lon))
    if area_key in data:
        setattr(
            obj, area_attr, None if data[area_key] is None else multipolygon_expr(data[area_key])
        )


def parse_geojson(value: str | None) -> dict[str, Any] | None:
    return json.loads(value) if value else None


def validate_geojson_polygon(value: dict[str, Any] | None) -> dict[str, Any] | None:
    """Light structural check only; full validity (ST_IsValid) is enforced by the database."""
    if value is None:
        return None
    if value.get("type") not in ("Polygon", "MultiPolygon") or not isinstance(
        value.get("coordinates"), list
    ):
        raise ValueError("must be a GeoJSON Polygon or MultiPolygon")
    return value
