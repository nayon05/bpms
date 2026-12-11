from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from app.shared.geo import validate_geojson_polygon


class _GridFields(BaseModel):
    address_line: str | None = Field(default=None, max_length=500)
    division: str | None = Field(default=None, max_length=100)
    district: str | None = Field(default=None, max_length=100)
    upazila: str | None = Field(default=None, max_length=100)
    elevation_m: Decimal | None = Field(
        default=None, ge=-500, le=9000, max_digits=8, decimal_places=2
    )
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    # Physical SITE boundary only; this is NOT an electrical service/coverage area.
    site_boundary: dict[str, Any] | None = None

    @field_validator("site_boundary")
    @classmethod
    def _geojson(cls, v: dict[str, Any] | None) -> dict[str, Any] | None:
        return validate_geojson_polygon(v)

    @model_validator(mode="after")
    def _pair(self) -> "_GridFields":
        if "latitude" in self.model_fields_set or "longitude" in self.model_fields_set:
            if (self.latitude is None) != (self.longitude is None):
                raise ValueError("latitude and longitude must be provided together (or both null)")
        return self


class GridCreate(_GridFields):
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=200)


class GridUpdate(_GridFields):
    code: str | None = Field(default=None, min_length=1, max_length=32)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    is_active: bool | None = None


class GridOut(BaseModel):
    id: int
    code: str
    name: str
    address_line: str | None
    division: str | None
    district: str | None
    upazila: str | None
    elevation_m: Decimal | None
    latitude: float | None
    longitude: float | None
    site_boundary: dict[str, Any] | None
    is_active: bool
