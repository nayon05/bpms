from datetime import date, datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class HolidayCoverageVersion(Base):
    """D-07: one immutable declaration of the dates the holiday calendar is complete for. Mirrors migration 0033; newest = in force."""

    __tablename__ = "holiday_coverage_versions"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    version_no: Mapped[int] = mapped_column()
    covered_from: Mapped[date | None] = mapped_column()
    covered_to: Mapped[date | None] = mapped_column()
    effective_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    reason: Mapped[str] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
