from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Identity, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

BREB_CODE = "BREB"


class Organization(Base):
    """The parent organization (migration 0039 allows exactly one row, BREB). A PBS row IS its PBS organization
    (`pbs.organization_id` -> BREB). No API writes this table; membership never grants anything (scope comes from the role)."""

    __tablename__ = "organizations"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
