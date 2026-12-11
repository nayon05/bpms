from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    ForeignKey,
    Identity,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.shared.orm import TimestampMixin


class TargetDefinition(TimestampMixin, Base):
    """Versioned, structured demand-target definition. Approval is the gate for production training.

    Constraints and the immutability trigger live in migration 0010. No row is ever seeded.
    """

    __tablename__ = "ml_target_definitions"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    version: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(Text)
    source_semantics: Mapped[str] = mapped_column(String(20))
    spec: Mapped[dict] = mapped_column(JSONB)  # type: ignore[type-arg]
    feeder_aggregation: Mapped[str] = mapped_column(String(10))
    eligible_statuses: Mapped[list[str]] = mapped_column(ARRAY(String))
    hour_convention: Mapped[str | None] = mapped_column(String(16))
    timezone: Mapped[str] = mapped_column(String(64), server_default=text("'Asia/Dhaka'"))
    status: Mapped[str] = mapped_column(String(10), server_default=text("'DRAFT'"))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approval_note: Mapped[str | None] = mapped_column(Text)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


from decimal import Decimal  # noqa: E402
from typing import Any  # noqa: E402

from sqlalchemy import Numeric, SmallInteger  # noqa: E402


class TrainingRun(Base):
    __tablename__ = "ml_training_runs"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    target_definition_id: Mapped[int] = mapped_column(
        ForeignKey("ml_target_definitions.id", ondelete="RESTRICT")
    )
    # GF (0040): exactly one subject, a PBS or a feeder (ck_*_one_subject); PBS reads filter on pbs_id, which a feeder row never matches
    pbs_id: Mapped[int | None] = mapped_column(ForeignKey("pbs.id", ondelete="RESTRICT"))
    feeder_id: Mapped[int | None] = mapped_column(ForeignKey("feeders.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(String(12), server_default=text("'QUEUED'"))
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("background_jobs.id", ondelete="RESTRICT")
    )
    date_from: Mapped[date] = mapped_column(Date)
    date_to: Mapped[date] = mapped_column(Date)
    model_name: Mapped[str] = mapped_column(String(30))
    data_cutoff: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dataset_hash: Mapped[str | None] = mapped_column(String(64))
    config: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    quality: Mapped[Any | None] = mapped_column(JSONB)
    dataset_policy: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB
    )  # D-02 (0030): eligibility used + exclusions per status
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ModelVersion(TimestampMixin, Base):
    """Registered model. Evidence columns are immutable (trigger); lifecycle per app.ml.registry_states."""

    __tablename__ = "ml_model_versions"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    target_definition_id: Mapped[int] = mapped_column(
        ForeignKey("ml_target_definitions.id", ondelete="RESTRICT")
    )
    # GF (0040): exactly one subject, a PBS or a feeder (ck_*_one_subject); PBS reads filter on pbs_id, which a feeder row never matches
    pbs_id: Mapped[int | None] = mapped_column(ForeignKey("pbs.id", ondelete="RESTRICT"))
    feeder_id: Mapped[int | None] = mapped_column(ForeignKey("feeders.id", ondelete="RESTRICT"))
    training_run_id: Mapped[int] = mapped_column(
        ForeignKey("ml_training_runs.id", ondelete="RESTRICT")
    )
    algorithm: Mapped[str] = mapped_column(String(30))
    artifact_path: Mapped[str] = mapped_column(String(500))
    artifact_sha256: Mapped[str] = mapped_column(String(64))
    artifact_format: Mapped[str] = mapped_column(String(30))
    feature_spec: Mapped[dict[str, Any]] = mapped_column(JSONB)
    hyperparameters: Mapped[dict[str, Any]] = mapped_column(JSONB)
    dataset_hash: Mapped[str] = mapped_column(String(64))
    data_cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    evaluation: Mapped[dict[str, Any]] = mapped_column(JSONB)
    acceptance: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(12), server_default=text("'CANDIDATE'"))
    supersedes_id: Mapped[int | None] = mapped_column(
        ForeignKey("ml_model_versions.id", ondelete="RESTRICT")
    )
    promoted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    promoted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archive_reason: Mapped[str | None] = mapped_column(String(200))


class PowerForecast(Base):
    """One row per (pbs, model, origin, horizon). Bounds and their level are NULL unless the model's evaluation passed the interval
    publication rule and FORECAST_INTERVALS_ENABLED is on; the CHECK ck_forecast_interval_valid keeps any stored interval well-formed."""

    __tablename__ = "power_forecasts"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    # GF (0040): exactly one subject, a PBS or a feeder (ck_*_one_subject); PBS reads filter on pbs_id, which a feeder row never matches
    pbs_id: Mapped[int | None] = mapped_column(ForeignKey("pbs.id", ondelete="RESTRICT"))
    feeder_id: Mapped[int | None] = mapped_column(ForeignKey("feeders.id", ondelete="RESTRICT"))
    target_definition_id: Mapped[int] = mapped_column(
        ForeignKey("ml_target_definitions.id", ondelete="RESTRICT")
    )
    model_version_id: Mapped[int] = mapped_column(
        ForeignKey("ml_model_versions.id", ondelete="RESTRICT")
    )
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    forecast_origin: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    target_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    horizon_hours: Mapped[int] = mapped_column(SmallInteger)
    predicted_mw: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    lower_mw: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    upper_mw: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    interval_level: Mapped[Decimal | None] = mapped_column(
        Numeric(4, 3)
    )  # e.g. 0.800; set iff the bounds are
    input_cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    data_quality_status: Mapped[str] = mapped_column(String(24))
    holiday_calendar_revision: Mapped[int | None] = (
        mapped_column()
    )  # D-07: set iff the model uses the holiday feature
    holiday_coverage_version: Mapped[int | None] = mapped_column()


class ModelDriftCheck(Base):
    """Result of one scheduled, ADVISORY drift check of one model (see app.ml.drift_check). Constraints, the unique key
    (model_version_id, check_date) and the immutability trigger live in migration 0017. Nothing reads this table to change a model.
    One subject (0041, `ck_drift_one_subject`): the model's PBS (retired PBS models) or its feeder."""

    __tablename__ = "model_drift_checks"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    model_version_id: Mapped[int] = mapped_column(
        ForeignKey("ml_model_versions.id", ondelete="RESTRICT")
    )
    target_definition_id: Mapped[int] = mapped_column(
        ForeignKey("ml_target_definitions.id", ondelete="RESTRICT")
    )
    pbs_id: Mapped[int | None] = mapped_column(ForeignKey("pbs.id", ondelete="RESTRICT"))
    feeder_id: Mapped[int | None] = mapped_column(ForeignKey("feeders.id", ondelete="RESTRICT"))
    job_id: Mapped[int | None] = mapped_column(
        ForeignKey("background_jobs.id", ondelete="SET NULL")
    )
    check_date: Mapped[date] = mapped_column(Date)
    window_start: Mapped[date] = mapped_column(Date)
    window_end: Mapped[date] = mapped_column(Date)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    result_status: Mapped[str] = mapped_column(String(24))
    n_forecasts: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    n_matched: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    n_interval: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    live_metrics: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    findings: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    policy: Mapped[dict[str, Any]] = mapped_column(JSONB)
    detector_version: Mapped[str] = mapped_column(String(40))
    error: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
