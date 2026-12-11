from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Text, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class EligibilityPolicyVersion(Base):
    """D-02: the one global, versioned entry-eligibility policy. Mirrors migration 0030; immutable and chronological by trigger."""

    __tablename__ = "entry_eligibility_policy_versions"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    version_no: Mapped[int] = mapped_column()
    statuses: Mapped[list[str]] = mapped_column(ARRAY(Text))
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
