from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.shared.geo import validate_geojson_polygon

Lat = Field(default=None, ge=-90, le=90)
Lon = Field(default=None, ge=-180, le=180)


class _PbsFields(BaseModel):
    address_line: str | None = Field(default=None, max_length=500)
    division: str | None = Field(default=None, max_length=100)
    district: str | None = Field(default=None, max_length=100)
    upazila: str | None = Field(default=None, max_length=100)
    postal_code: str | None = Field(default=None, max_length=20)
    contact_phone: str | None = Field(default=None, max_length=50)
    contact_email: str | None = Field(default=None, max_length=255)
    latitude: float | None = Lat
    longitude: float | None = Lon
    service_area: dict[str, Any] | None = None  # GeoJSON Polygon/MultiPolygon, SRID 4326

    @field_validator("service_area")
    @classmethod
    def _geojson(cls, v: dict[str, Any] | None) -> dict[str, Any] | None:
        return validate_geojson_polygon(v)

    @model_validator(mode="after")
    def _pair(self) -> "_PbsFields":
        if "latitude" in self.model_fields_set or "longitude" in self.model_fields_set:
            if (self.latitude is None) != (self.longitude is None):
                raise ValueError("latitude and longitude must be provided together (or both null)")
        return self


class PbsCreate(_PbsFields):
    zone_id: int
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=200)


class PbsUpdate(_PbsFields):
    zone_id: int | None = None
    code: str | None = Field(default=None, min_length=1, max_length=32)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    is_active: bool | None = None


class PbsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    zone_id: int
    code: str
    name: str
    address_line: str | None
    division: str | None
    district: str | None
    upazila: str | None
    postal_code: str | None
    contact_phone: str | None
    contact_email: str | None
    latitude: float | None
    longitude: float | None
    service_area: dict[str, Any] | None
    is_active: bool
