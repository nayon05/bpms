"""G3: the pure part of the near-a-point filter (no framework imports, so it is testable anywhere). The SQL and HTTP
parts are in app.shared.spatial."""

from dataclasses import dataclass

MAX_RADIUS_KM = 500.0


@dataclass(frozen=True)
class Near:
    lat: float
    lon: float
    radius_km: float

    @property
    def meters(self) -> float:
        return self.radius_km * 1000.0


def parse_near(lat: float | None, lon: float | None, radius_km: float | None) -> Near | None:
    """All three values or none. Raises ValueError with a message fit for the API caller."""
    given = [v is not None for v in (lat, lon, radius_km)]
    if not any(given):
        return None
    if not all(given):
        raise ValueError("near_lat, near_lon and radius_km must be given together")
    assert lat is not None and lon is not None and radius_km is not None
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError("near_lat must be within -90..90 and near_lon within -180..180")
    if not 0 < radius_km <= MAX_RADIUS_KM:
        raise ValueError(f"radius_km must be greater than 0 and at most {MAX_RADIUS_KM:g}")
    return Near(lat, lon, radius_km)
