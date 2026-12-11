from decimal import Decimal

from geoalchemy2 import Geometry
from sqlalchemy import BigInteger, Boolean, Identity, Numeric, String, true
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.shared.orm import TimestampMixin


class Grid(TimestampMixin, Base):
    """A Grid is NOT assigned to a Zone or PBS; that relationship derives from feeders."""

    __tablename__ = "grids"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    address_line: Mapped[str | None] = mapped_column(String(500))
    division: Mapped[str | None] = mapped_column(String(100))
    district: Mapped[str | None] = mapped_column(String(100))
    upazila: Mapped[str | None] = mapped_column(String(100))
    elevation_m: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    site_point = mapped_column(Geometry("POINT", srid=4326, spatial_index=False), nullable=True)
    # Physical site boundary only; NOT an electrical service/coverage area.
    site_boundary = mapped_column(
        Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=true())
