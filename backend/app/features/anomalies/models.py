from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Numeric, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class AnomalyDetection(Base):
    """A statistical flag for human review (see app.ml.anomaly).

    Constraints, the unique index and the immutability trigger live in migration 0012. It is not a
    finding that a measurement is wrong."""

    __tablename__ = "anomaly_detections"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    pbs_id: Mapped[int] = mapped_column(ForeignKey("pbs.id", ondelete="RESTRICT"))
    feeder_id: Mapped[int | None] = mapped_column(ForeignKey("feeders.id", ondelete="RESTRICT"))
    measure: Mapped[str] = mapped_column(String(30))
    rule: Mapped[str] = mapped_column(String(20))
    ts_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ts_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    observed: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    expected: Mapped[Decimal | None] = mapped_column(Numeric(14, 3))
    score: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    detector_version: Mapped[str] = mapped_column(String(40))
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    status: Mapped[str] = mapped_column(String(12), server_default="OPEN")
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AnomalyFlatRunVersion(Base):
    """U-8: the one global, versioned FLAT_RUN threshold (elapsed minutes). Mirrors migration 0029; immutable and chronological
    by trigger."""

    __tablename__ = "anomaly_flat_run_versions"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    version_no: Mapped[int] = mapped_column()
    threshold_minutes: Mapped[int] = mapped_column()
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
