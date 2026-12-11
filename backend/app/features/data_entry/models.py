from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Identity,
    Numeric,
    SmallInteger,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.shared.orm import TimestampMixin

MW = Numeric(12, 3)  # exact decimal MW, never float


class HourlyPowerEntry(TimestampMixin, Base):
    """Grain: assignment + period (UNIQUE (assignment_id, period_start_at), migration 0036). entry_date/entry_hour is the legacy
    label: entry_hour is set only on the 00:00/60-minute grid (trigger trg_entries_period_validate)."""

    __tablename__ = "hourly_power_entries"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    assignment_id: Mapped[int] = mapped_column(BigInteger)
    feeder_id: Mapped[int] = mapped_column(BigInteger)
    pbs_id: Mapped[int] = mapped_column(BigInteger)  # composite FK to assignments in the DB
    entry_date: Mapped[date]
    entry_hour: Mapped[int | None] = mapped_column(
        SmallInteger
    )  # NULL off the standard grid (0036)
    received_from_grid_mw: Mapped[Decimal | None] = mapped_column(MW)
    local_generation_mw: Mapped[Decimal | None] = mapped_column(MW)
    loadshed_mw: Mapped[Decimal | None] = mapped_column(MW)
    # DEM-1 (migration 0037): read-only. DERIVED rows: Gen + Grid + Load Shed + Loss, computed by the database trigger
    # trg_entries_demand_derive (NULL when a component is missing). ENTERED rows: historical operator-typed value, kept as is.
    demand_mw: Mapped[Decimal | None] = mapped_column(MW)
    # ENTERED | DERIVED; maintained by the database (default DERIVED, never written by the application).
    demand_source: Mapped[str] = mapped_column(String(8), server_default=text("'DERIVED'"))
    # C10 system loss (migration 0018): NULL = unknown (historical rows), new rows default to 0 in the DB.
    loss_mw: Mapped[Decimal | None] = mapped_column(MW, server_default=text("0"))
    status: Mapped[str] = mapped_column(String(16), server_default=text("'DRAFT'"))
    version: Mapped[int] = mapped_column(server_default=text("1"))
    entered_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    submitted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Canonical period identity (migration 0022; docs/operational-time-tou-data-model.md), NOT NULL since 0035. Written by
    # data_entry.service (Task 6) for every new entry. Legacy rows were filled by the U-1 hour-beginning backfill (0034); a row
    # inserted without a period by a legacy-only writer gets it derived by trigger (0035). Both are marked period_backfilled.
    period_start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    period_end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    operational_date: Mapped[date]
    period_number: Mapped[int] = mapped_column(SmallInteger)
    schedule_version_id: Mapped[int] = mapped_column(
        ForeignKey("operational_schedule_versions.id", ondelete="RESTRICT")
    )
    period_kind: Mapped[str] = mapped_column(String(12), server_default=text("'REGULAR'"))
    is_late: Mapped[bool] = mapped_column(server_default=text("false"))
    late_reason: Mapped[str | None] = mapped_column(Text)
    first_recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # U-1 provenance (0034/0035): true = the period was derived from entry_date/entry_hour (backfill or legacy-only insert), not
    # resolved through the PBS's schedule; never set by the services.
    period_backfilled: Mapped[bool] = mapped_column(server_default=text("false"))


class HourlyPowerEntryRevision(Base):
    """Append-only; written by a DB trigger on every value/status change."""

    __tablename__ = "hourly_power_entry_revisions"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    entry_id: Mapped[int] = mapped_column(
        ForeignKey("hourly_power_entries.id", ondelete="RESTRICT")
    )
    revision_no: Mapped[int]
    received_from_grid_mw: Mapped[Decimal | None] = mapped_column(MW)
    local_generation_mw: Mapped[Decimal | None] = mapped_column(MW)
    loadshed_mw: Mapped[Decimal | None] = mapped_column(MW)
    demand_mw: Mapped[Decimal | None] = mapped_column(MW)
    loss_mw: Mapped[Decimal | None] = mapped_column(MW)
    demand_source: Mapped[str] = mapped_column(
        String(8), server_default=text("'ENTERED'")
    )  # copied by the trigger (0037)
    status: Mapped[str] = mapped_column(String(16))
    changed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    change_reason: Mapped[str | None] = mapped_column(Text)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # Migration 0025: when the server received the write (NULL for revisions older than the migration) and whether that
    # particular write was late. Filled by the revision trigger; never written by the application directly.
    server_received_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    is_late_write: Mapped[bool] = mapped_column(server_default=text("false"))
