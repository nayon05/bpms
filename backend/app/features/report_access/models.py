from datetime import date, datetime

from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Identity, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ReportViewerPbsGrant(Base):
    """D-04 (amended by 0039): one granted PBS for one REB_REPORT_VIEWER. Mirrors migrations 0031/0039: never deleted; only the revocation is written, once."""

    __tablename__ = "report_viewer_pbs_grants"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    pbs_id: Mapped[int] = mapped_column(ForeignKey("pbs.id"))
    valid_to: Mapped[date | None] = mapped_column(
        Date
    )  # inclusive, Asia/Dhaka; NULL = until revoked
    reason: Mapped[str] = mapped_column(Text)
    granted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id")
    )  # NULL with revoked_at = automatic revocation
    revoke_reason: Mapped[str | None] = mapped_column(Text)
