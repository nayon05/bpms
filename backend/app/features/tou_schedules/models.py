"""TOU schedules (Task 4). Mirrors migration 0023; lifecycle, immutability and coverage rules live in the database.

Class names end in Row/Entry on purpose: the pure engine (app/shared/tou.py) has its own TouScheduleVersion/TimeBand value
objects and the two must never be confused. Nothing in the application reads or writes these tables yet.
"""

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Identity,
    SmallInteger,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.shared.orm import TimestampMixin


class TouSchedule(Base):
    __tablename__ = "tou_schedules"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    schedule_key: Mapped[str] = mapped_column(String(60))
    description: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TouScheduleVersionRow(Base):
    """DRAFT -> ACTIVE -> RETIRED. Bands change only while DRAFT; an ACTIVE/RETIRED version is frozen (trigger)."""

    __tablename__ = "tou_schedule_versions"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    tou_schedule_id: Mapped[int] = mapped_column(
        ForeignKey("tou_schedules.id", ondelete="RESTRICT")
    )
    version_no: Mapped[int]
    timezone: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(10), server_default=text("'DRAFT'"))
    description: Mapped[str | None] = mapped_column(Text)
    activated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TouTimeBandRow(Base):
    """[start_minute, start_minute + duration_minutes) modulo 1440 of the local day; may cross midnight."""

    __tablename__ = "tou_time_bands"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    tou_schedule_version_id: Mapped[int] = mapped_column(
        ForeignKey("tou_schedule_versions.id", ondelete="RESTRICT")
    )
    day_type: Mapped[str] = mapped_column(String(10))
    category: Mapped[str] = mapped_column(String(20))
    start_minute: Mapped[int] = mapped_column(SmallInteger)
    duration_minutes: Mapped[int] = mapped_column(SmallInteger)


class TouHolidayEntry(Base):
    """Append-only national holiday date (open decision U-9); only the revoke columns may be set, once."""

    __tablename__ = "tou_holiday_calendar_entries"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    holiday_date: Mapped[date]
    name: Mapped[str] = mapped_column(String(200))
    added_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    add_reason: Mapped[str | None] = mapped_column(Text)
    revoked_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoke_reason: Mapped[str | None] = mapped_column(Text)


class TouHolidayRevision(Base):
    """B5 (U-9): append-only revision log of the holiday calendar, written by a database trigger (migration 0027)."""

    __tablename__ = "tou_holiday_calendar_revisions"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    revision_no: Mapped[int]
    action: Mapped[str] = mapped_column(String(10))
    holiday_entry_id: Mapped[int] = mapped_column(ForeignKey("tou_holiday_calendar_entries.id"))
    holiday_date: Mapped[date]
    changed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    reason: Mapped[str | None] = mapped_column(Text)
    retroactive: Mapped[bool] = mapped_column(server_default="false")


class PbsTouAssignmentHistory(Base):
    """B7 (U-12): append-only history of PBS TOU assignments, written by a database trigger (migration 0028)."""

    __tablename__ = "pbs_tou_assignment_history"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    assignment_id: Mapped[int] = mapped_column(BigInteger)
    revision_no: Mapped[int]
    event: Mapped[str] = mapped_column(String(16))
    pbs_id: Mapped[int] = mapped_column(BigInteger)
    tou_schedule_version_id: Mapped[int] = mapped_column(BigInteger)
    effective_from: Mapped[date]
    effective_to: Mapped[date | None]
    previous_effective_to: Mapped[date | None]
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    changed_by: Mapped[int | None] = mapped_column(BigInteger)
    reason: Mapped[str | None] = mapped_column(Text)


class PbsTouAssignment(TimestampMixin, Base):
    """Effective-dated, inclusive [effective_from, effective_to]; NULL end = open-ended; no overlap per PBS; ACTIVE versions only."""

    __tablename__ = "pbs_tou_schedule_assignments"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    pbs_id: Mapped[int] = mapped_column(ForeignKey("pbs.id", ondelete="RESTRICT"))
    tou_schedule_version_id: Mapped[int] = mapped_column(
        ForeignKey("tou_schedule_versions.id", ondelete="RESTRICT")
    )
    effective_from: Mapped[date]
    effective_to: Mapped[date | None]
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
