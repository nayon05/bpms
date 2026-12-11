"""Operational schedules (Task 3). Mirrors migration 0021; constraints and triggers live in the database.

Versions are immutable (no UPDATE/DELETE/TRUNCATE; trigger) and only the initial profile is accepted by the database
(ck_schedule_profile_gate). Nothing in the application reads or writes these tables yet.
"""

from datetime import date, datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, SmallInteger, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.shared.orm import TimestampMixin


class OperationalSchedule(Base):
    __tablename__ = "operational_schedules"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    schedule_key: Mapped[str] = mapped_column(String(60))
    description: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OperationalScheduleVersion(Base):
    """Immutable parameter set. day_start_minute is minutes after local midnight."""

    __tablename__ = "operational_schedule_versions"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    schedule_id: Mapped[int] = mapped_column(
        ForeignKey("operational_schedules.id", ondelete="RESTRICT")
    )
    version_no: Mapped[int]
    timezone: Mapped[str] = mapped_column(String(64))
    day_start_minute: Mapped[int] = mapped_column(SmallInteger)
    period_minutes: Mapped[int] = mapped_column(SmallInteger)
    period_convention: Mapped[str] = mapped_column(String(10))
    grace_minutes: Mapped[int] = mapped_column(SmallInteger)
    late_entry_policy: Mapped[str] = mapped_column(String(20))
    description: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PbsOperationalScheduleAssignment(TimestampMixin, Base):
    """Effective-dated, inclusive [effective_from, effective_to]; NULL effective_to = open-ended; no overlap per PBS (DB)."""

    __tablename__ = "pbs_operational_schedule_assignments"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    pbs_id: Mapped[int] = mapped_column(ForeignKey("pbs.id", ondelete="RESTRICT"))
    schedule_version_id: Mapped[int] = mapped_column(
        ForeignKey("operational_schedule_versions.id", ondelete="RESTRICT")
    )
    effective_from: Mapped[date]
    effective_to: Mapped[date | None]
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class OperationalGraceVersion(Base):
    """B1 (U-5, U-10): the one global, versioned grace period. Mirrors migration 0026; immutable and chronological by trigger."""

    __tablename__ = "operational_grace_versions"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    version_no: Mapped[int] = mapped_column()
    grace_minutes: Mapped[int] = mapped_column(SmallInteger)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
