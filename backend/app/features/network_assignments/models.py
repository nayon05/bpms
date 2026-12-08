from datetime import date

from sqlalchemy import BigInteger, ForeignKey, Identity
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.shared.orm import TimestampMixin


class FeederPbsAssignment(TimestampMixin, Base):
    """Effective-dated, inclusive [effective_from, effective_to]; NULL effective_to = open-ended.

    Non-overlap and entry-date validity are enforced by PostgreSQL (see migration 0004/0005).
    """

    __tablename__ = "feeder_pbs_assignments"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    feeder_id: Mapped[int] = mapped_column(ForeignKey("feeders.id", ondelete="RESTRICT"))
    pbs_id: Mapped[int] = mapped_column(ForeignKey("pbs.id", ondelete="RESTRICT"))
    effective_from: Mapped[date]
    effective_to: Mapped[date | None]
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
