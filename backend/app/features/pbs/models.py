from geoalchemy2 import Geometry
from sqlalchemy import BigInteger, Boolean, FetchedValue, ForeignKey, Identity, String, true
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.shared.orm import TimestampMixin


class Pbs(TimestampMixin, Base):
    __tablename__ = "pbs"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    zone_id: Mapped[int] = mapped_column(ForeignKey("zones.id", ondelete="RESTRICT"))
    # 0039: always BREB, set by the database on insert and immutable (a client never chooses it)
    organization_id: Mapped[int] = mapped_column(
        ForeignKey("organizations.id", ondelete="RESTRICT"), server_default=FetchedValue()
    )
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    address_line: Mapped[str | None] = mapped_column(String(500))
    division: Mapped[str | None] = mapped_column(String(100))
    district: Mapped[str | None] = mapped_column(String(100))
    upazila: Mapped[str | None] = mapped_column(String(100))
    postal_code: Mapped[str | None] = mapped_column(String(20))
    contact_phone: Mapped[str | None] = mapped_column(String(50))
    contact_email: Mapped[str | None] = mapped_column(String(255))
    # Authoritative geometry (no duplicate lat/lon columns). Nullable until verified.
    office_point = mapped_column(Geometry("POINT", srid=4326, spatial_index=False), nullable=True)
    service_area = mapped_column(
        Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=true())
