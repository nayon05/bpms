from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.features.forecasting.aggregation_schemas import MissingFeederOut, SourceOut

NOPROTECT = ConfigDict(protected_namespaces=())  # fields such as model_version_id are intentional


# ---- forecasts / actuals / accuracy ----------------------------------------------------------------
class ModelBrief(BaseModel):
    model_config = NOPROTECT
    id: int
    algorithm: str
    status: str
    target_definition_id: int
    target_name: str
    target_version: int
    promoted_at: datetime | None
    dataset_hash: str


class ForecastPoint(BaseModel):
    """GF revision 2: one hour of a PBS forecast = the sum of the forecasts of the feeders assigned to the PBS in that hour."""

    horizon_hours: int
    target_ts: datetime
    status: Literal["COMPLETE", "PARTIAL", "MISSING"]
    # COMPLETE: the PBS total; PARTIAL: the sum of the available feeders ONLY (not a PBS total); MISSING: null (never zero)
    predicted_mw: Decimal | None
    # always null: summed feeder intervals are not a valid PBS interval (GF-15)
    lower_mw: Decimal | None = None
    upper_mw: Decimal | None = None
    data_quality_status: str | None  # OK, or the first non-OK quality status among the sources
    available_feeder_count: int
    total_feeder_count: int
    missing_feeders: list[MissingFeederOut]
    sources: list[SourceOut]


class TargetRef(BaseModel):
    id: int
    name: str
    version: int
    status: str


class PbsForecastResponse(BaseModel):
    pbs_id: int
    # NO_ACTIVE_MODEL: no feeder assigned to this PBS has an ACTIVE model (for the target); NO_FORECAST_YET: none has forecast yet
    availability: Literal["OK", "NO_ACTIVE_MODEL", "NO_FORECAST_YET"]
    target: TargetRef | None
    active_feeder_models: int  # ACTIVE models of the PBS's feeders for this target
    other_active_targets: int  # further targets with ACTIVE feeder models for this PBS
    forecast_origin: datetime | None
    generated_at: datetime | None
    input_cutoff: datetime | None
    data_quality_status: str | None
    stale: bool | None
    points: list[ForecastPoint]
    intervals_available: bool = False
    interval_level: Decimal | None = (
        None  # nominal level of the bounds (e.g. 0.800); null when there are none
    )
    holiday_calendar_revision: int | None = (
        None  # D-07: the calendar revision / coverage version this forecast used;
    )
    holiday_coverage_version: int | None = None  # null when the model has no holiday feature
    notes: list[str]


class ActualPoint(BaseModel):
    ts: datetime
    value_mw: (
        float | None
    )  # null when the hour is missing/partial/unusable under the target definition
    status: str
    feeders_expected: int
    feeders_reporting: int


class ActualsResponse(BaseModel):
    pbs_id: int
    target_definition_id: int
    target_status: str
    official: bool
    hour_convention: str
    as_of: datetime
    date_from: date
    date_to: date
    points: list[ActualPoint]
    warnings: list[str]


class AccuracyGroup(BaseModel):
    model_config = NOPROTECT
    model_version_id: (
        int | None
    )  # GF revision 2: null = the PBS aggregate (sum of feeder forecasts)
    algorithm: str  # "feeder_sum" for the PBS aggregate
    target_definition_id: int
    horizon_hours: int | None  # null = all horizons
    n_forecasts: int
    n_matched: int
    matched_pct: float | None
    mae: float | None
    rmse: float | None
    wape: float | None
    bias: float | None
    bias_pct: float | None
    small_sample: bool
    n_interval: int = 0  # matched forecasts that carried bounds
    interval_coverage: float | None = (
        None  # share of those whose actual fell inside [lower, upper]; live, not training-time
    )
    interval_small_sample: bool = True
    # GF-15: hours with feeder forecasts that were not COMPLETE (a missing feeder) are never scored; counted here
    incomplete_hours_excluded: int = 0


class DriftFinding(BaseModel):
    """One advisory observation about a model's live behaviour (see app.ml.drift). `info` notes explain why nothing could be assessed."""

    code: str
    severity: str  # "warning" | "info"
    model_version_id: int
    message: str
    observed: float | None = None
    expected: float | None = None
    n: int | None = None


class AccuracyResponse(BaseModel):
    pbs_id: int
    date_from: date
    date_to: date
    as_of: datetime
    groups: list[AccuracyGroup]
    forecasts_pending: int
    warnings: list[str]
    drift: list[
        DriftFinding
    ] = []  # advisory: live window versus each model's training-time evaluation


# ---- models / training runs --------------------------------------------------------------------------
class ModelOut(BaseModel):
    model_config = NOPROTECT
    id: int
    target_definition_id: int
    pbs_id: int | None  # GF: exactly one of pbs_id / feeder_id names the model's subject
    feeder_id: int | None
    training_run_id: int
    algorithm: str
    status: str
    dataset_hash: str
    data_cutoff: datetime
    evaluation_summary: dict[str, Any] | None
    acceptance: dict[str, Any] | None
    supersedes_id: int | None
    promoted_by: int | None
    promoted_at: datetime | None
    archived_at: datetime | None
    archive_reason: str | None
    created_at: datetime


class ModelDetail(ModelOut):
    evaluation: dict[str, Any]
    feature_spec: dict[str, Any]
    hyperparameters: dict[str, Any]


class EvalOverrides(BaseModel):
    max_folds: int | None = Field(default=None, ge=1, le=20)
    min_train_days: int | None = Field(default=None, ge=14, le=400)
    test_days: int | None = Field(default=None, ge=1, le=30)
    step_days: int | None = Field(default=None, ge=1, le=30)
    min_train_rows: int | None = Field(default=None, ge=100, le=100_000)
    horizons: list[int] | None = Field(default=None, min_length=1, max_length=24)

    @field_validator("horizons")
    @classmethod
    def _horizons(cls, v: list[int] | None) -> list[int] | None:
        if v is not None and (len(set(v)) != len(v) or any(h < 1 or h > 24 for h in v)):
            raise ValueError("horizons must be unique integers within 1..24")
        return v


class TrainingRequest(BaseModel):
    model_config = NOPROTECT
    target_definition_id: int
    pbs_id: int | None = None  # GF: exactly one of pbs_id / feeder_id
    feeder_id: int | None = None
    date_from: date | None = None
    date_to: date | None = None
    model_name: Literal["hist_gbr", "xgboost"] = "hist_gbr"
    eval_overrides: EvalOverrides | None = None


class TrainingRunOut(BaseModel):
    model_config = NOPROTECT
    id: int
    target_definition_id: int
    pbs_id: int | None  # GF: exactly one of pbs_id / feeder_id names the run's subject
    feeder_id: int | None
    status: str
    requested_by: int
    job_id: int | None
    date_from: date
    date_to: date
    model_name: str
    data_cutoff: datetime | None
    dataset_hash: str | None
    dataset_policy: (
        dict[str, Any] | None
    )  # D-02: eligibility policy version, statuses used, entries excluded per status
    metrics: dict[str, Any] | None
    error: str | None
    model_version_id: int | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class PromoteRequest(BaseModel):
    """Acceptance criteria. Every field is REQUIRED: the business has not defined defaults (open decision #10)."""

    min_relative_wape_improvement_pct: float = Field(ge=-1000, le=100)
    max_abs_bias_pct: float = Field(ge=0, le=1000)
    min_folds: int = Field(ge=1, le=100)
    min_test_rows: int = Field(ge=1)
    required_horizons: list[int] = Field(min_length=1, max_length=24)

    @field_validator("required_horizons")
    @classmethod
    def _horizons(cls, v: list[int]) -> list[int]:
        if len(set(v)) != len(v) or any(h < 1 or h > 24 for h in v):
            raise ValueError("required_horizons must be unique integers within 1..24")
        return v


class RejectRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=200)


class OverviewResponse(BaseModel):
    """G2: the forecast dashboard in one response (forecast + recent actuals + recent accuracy)."""

    pbs_id: int
    as_of: datetime
    forecast: PbsForecastResponse
    actuals: ActualsResponse | None = (
        None  # null: no ACTIVE model, or the section failed (see errors)
    )
    accuracy: AccuracyResponse | None = (
        None  # null: no forecast available yet, or the section failed
    )
    errors: dict[str, str] = Field(
        default_factory=dict
    )  # section name -> service-layer message; empty when all is well
