"""Worker task handlers (DB + ML glue; no FastAPI). Each handler gets its own Session and commits its own work.

Training: re-check the approval gate -> dataset as of a recorded cutoff -> rolling-origin evaluation -> final fit ->
checksummed artifact -> register a CANDIDATE. It NEVER promotes.
Forecast: load the ACTIVE model (checksum verified) -> data as known now -> forecast -> idempotent insert.
"""

import logging
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.context import RequestContext
from app.features.anomalies.scan import run_anomaly_scan_job
from app.features.audit import service as audit
from app.features.eligibility.service import in_force as eligibility_in_force
from app.features.forecasting import aggregation_repository as arepo
from app.features.forecasting.aggregation import attribute
from app.features.forecasting.drift_job import run_drift_check_job
from app.features.forecasting.models import ModelVersion, TargetDefinition, TrainingRun
from app.features.forecasting.scoring import dataset_config_for
from app.features.holiday_coverage.repository import context_at as holiday_context_at
from app.features.maintenance.purge import run_maintenance_job
from app.jobs.queue import ClaimedJob
from app.jobs.states import NonRetryableError
from app.ml import quality
from app.ml.artifacts import load_model, safe_artifact_path, save_model
from app.ml.dataset import DatasetConfig, DatasetResult
from app.ml.evaluation import EvalConfig
from app.ml.extract import build_dataset, build_feeder_dataset
from app.ml.features import checked_feature_columns, series_from_dataset, series_of
from app.ml.gate import require_trainable
from app.ml.holidays import HOLIDAY_COLUMN
from app.ml.intervals import bounds_for_insert
from app.ml.pipeline import forecast_from_series, train_candidate
from app.shared.eligibility_policy import canonical
from app.shared.timezone import business_today

log = logging.getLogger("bpms.worker")
ALLOWED_EVAL_OVERRIDES = {
    "max_folds",
    "min_train_days",
    "test_days",
    "step_days",
    "min_train_rows",
    "horizons",
}
WORKER_CTX = RequestContext(user_agent="worker")


def eval_config_for(run: TrainingRun, settings: Settings) -> EvalConfig:
    over = {
        k: v
        for k, v in (run.config or {}).get("eval_overrides", {}).items()
        if k in ALLOWED_EVAL_OVERRIDES
    }
    if "horizons" in over:
        over["horizons"] = tuple(over["horizons"])
    return EvalConfig(
        model_name=run.model_name,
        n_jobs=settings.worker_cpu_threads,
        data_latency_hours=settings.forecast_data_latency_hours,
        **over,
    )


def sync_run_with_job(db: Session, job_id: int, action: str, error: str | None = None) -> None:
    """Keep ml_training_runs consistent when the queue requeues or fails its job (retry, crash recovery)."""
    if action == "REQUEUE":
        db.execute(
            text(
                "UPDATE ml_training_runs SET status = 'QUEUED', started_at = NULL, error = :e "
                "WHERE job_id = :j AND status IN ('QUEUED', 'RUNNING')"
            ),
            {"j": job_id, "e": error},
        )
    elif action == "FAIL":
        db.execute(
            text(
                "UPDATE ml_training_runs SET status = 'FAILED', finished_at = now(), error = :e "
                "WHERE job_id = :j AND status IN ('QUEUED', 'RUNNING')"
            ),
            {"j": job_id, "e": (error or "job failed")[:2000]},
        )


def subject_dataset(
    db: Session,
    cfg: DatasetConfig,
    pbs_id: int | None,
    feeder_id: int | None,
    d_from: date,
    d_to: date,
    as_of: datetime,
) -> tuple[DatasetResult, pd.Series]:
    """The dataset and hourly series of a run's or model's ONE subject: a PBS, or a feeder (GF-1)."""
    if feeder_id is not None:
        ds = build_feeder_dataset(db, cfg, feeder_id, d_from, d_to, as_of)
        return ds, series_of(ds.frame)
    if pbs_id is None:  # pragma: no cover - ck_*_one_subject makes this impossible
        raise NonRetryableError("a run or model must name a PBS or a feeder")
    ds = build_dataset(db, cfg, [pbs_id], d_from, d_to, as_of)
    return ds, series_from_dataset(ds.frame, pbs_id)


def assigned_hours(db: Session, feeder_id: int, hours: list[datetime]) -> set[datetime]:
    """The hours (UTC instants) in which the feeder has an effective PBS assignment (GF-10 attribution, the one rule the
    aggregates use)."""
    if not hours:
        return set()
    feeder = arepo.feeders(db, ids=[feeder_id])
    utc = [h.astimezone(UTC) for h in hours]
    d_from = min(utc).date() - timedelta(days=1)
    d_to = max(utc).date() + timedelta(days=1)
    spans = arepo.assignments(db, [feeder_id], d_from, d_to)
    lookup = arepo.day_start_lookup(db, {s.pbs_id for s in spans})
    return {h for (_f, h) in attribute(utc, feeder, spans, lookup)}


def run_training_job(db: Session, job: ClaimedJob, settings: Settings) -> dict[str, Any]:
    run = db.get(TrainingRun, int(job.payload["run_id"]), with_for_update=True)
    if run is None:
        raise NonRetryableError("training run not found")
    if run.status == "SUCCEEDED":
        return {"skipped": "run already succeeded"}
    run.status, run.started_at, run.error = "RUNNING", datetime.now(UTC), None
    db.commit()

    target = require_trainable(
        db.get(TargetDefinition, run.target_definition_id)
    )  # second gate (the first one is at request time); AppError => no retry
    as_of = datetime.now(UTC)
    run.data_cutoff = as_of
    ds, series = subject_dataset(
        db, dataset_config_for(target), run.pbs_id, run.feeder_id, run.date_from, run.date_to, as_of
    )
    run.dataset_hash = ds.meta["dataset_hash"]
    policy = eligibility_in_force(db, as_of)
    run.dataset_policy = {  # D-02: what counted, under which central policy, and what was left out (counts per status)
        "eligibility_policy_version": policy.version_no,
        "policy_statuses": list(canonical(policy.statuses)),
        "eligible_statuses_used": list(canonical(target.eligible_statuses)),
        "differs_from_policy": set(target.eligible_statuses) != set(policy.statuses),
        "extracted_at": as_of.isoformat(),
        "entries_considered": ds.meta["entries_considered"],
        "excluded_by_status": ds.meta["excluded_by_status"],
    }
    audit.record(
        db,
        WORKER_CTX,
        actor_user_id=run.requested_by,
        action="training.dataset_extracted",
        entity_type="ml_training_run",
        entity_id=run.id,
        new={**run.dataset_policy, "dataset_hash": run.dataset_hash},
    )
    db.commit()  # the exclusion audit survives even if training fails afterwards
    run.quality = quality.summarize(
        ds.frame, ds.coverage_changes, "pbs_id" if run.feeder_id is None else "feeder_id"
    )
    cfg = eval_config_for(run, settings)
    holidays = holiday_context_at(
        db, as_of, target.timezone
    )  # D-07: every new model gets the calendar pinned at extraction
    out = train_candidate(series, cfg, holidays)

    base = Path(settings.artifact_dir)
    rel, sha, fmt = save_model(
        base,
        f"{run.target_definition_id}/{run.pbs_id}"
        if run.feeder_id is None
        else f"{run.target_definition_id}/feeder-{run.feeder_id}",
        run.model_name,
        out.model,
        group_readable=settings.artifact_group_readable,
    )
    try:
        ev = out.evaluation
        best = ev["best_baseline"]
        mv = ModelVersion(
            target_definition_id=run.target_definition_id,
            pbs_id=run.pbs_id,
            feeder_id=run.feeder_id,
            training_run_id=run.id,
            algorithm=run.model_name,
            artifact_path=rel,
            artifact_sha256=sha,
            artifact_format=fmt,
            feature_spec={
                "feature_columns": out.feature_columns,
                "horizons": out.horizons,
                "hour_convention": target.hour_convention,
                "timezone": target.timezone,
                "feeder_aggregation": target.feeder_aggregation,
                "eligible_statuses": target.eligible_statuses,
                "target_spec": target.spec,
                "partial_policy": "drop",
                "n_train_rows": out.n_train_rows,
                "last_target_ts": out.last_target_ts,
                "data_latency_hours": out.data_latency_hours,
                "holidays": holidays.spec(),
                "assumptions": [
                    "origin interval value is available at forecast time (no data-entry latency)"
                ]
                if not out.data_latency_hours
                else [
                    f"entries arrive {out.data_latency_hours} h late (configured); forecasts start {out.data_latency_hours} h after the last entered hour"
                ],
            },
            hyperparameters=out.hyperparameters,
            dataset_hash=run.dataset_hash,
            data_cutoff=as_of,
            evaluation=ev,
        )
        db.add(mv)
        run.metrics = {
            "candidate": ev["candidate"],
            "best_baseline": best,
            "n_folds_used": ev["n_folds_used"],
            "improvement_vs_best_baseline_pct": ev["comparison"][best]["relative_improvement_pct"]
            if best
            else None,
            "limitations": ev["limitations"],
        }
        run.status, run.finished_at = "SUCCEEDED", datetime.now(UTC)
        db.flush()
        audit.record(
            db,
            WORKER_CTX,
            actor_user_id=run.requested_by,
            action="model.train_completed",
            entity_type="ml_training_run",
            entity_id=run.id,
            new={
                "model_version_id": mv.id,
                "dataset_hash": run.dataset_hash,
                "status": "CANDIDATE",
                "dataset_policy": run.dataset_policy,
                "holidays": holidays.spec(),
            },
        )
        db.commit()
    except Exception:
        db.rollback()
        try:  # do not leave an orphan artifact behind a failed registration
            safe_artifact_path(base, rel).unlink(missing_ok=True)
        except OSError:  # pragma: no cover
            log.warning("could not remove orphan artifact %s", rel)
        raise
    return {"model_version_id": mv.id, "run_id": run.id}


_INSERT_COLUMNS = """
INSERT INTO power_forecasts (pbs_id, feeder_id, target_definition_id, model_version_id, generated_at, forecast_origin,
                             target_ts, horizon_hours, predicted_mw, input_cutoff, data_quality_status,
                             lower_mw, upper_mw, interval_level, holiday_calendar_revision, holiday_coverage_version)
VALUES (:p, :f, :t, :m, :g, :o, :ts, :h, :v, :c, :q, :lo, :up, :lv, :hr, :hc)"""
_PBS_FORECAST_INSERT = (
    _INSERT_COLUMNS
    + "\nON CONFLICT (pbs_id, model_version_id, forecast_origin, horizon_hours) DO NOTHING RETURNING id"
)
# GF: the partial unique index uq_feeder_forecast_idempotent (0040) is the arbiter of a feeder forecast
_FEEDER_FORECAST_INSERT = (
    _INSERT_COLUMNS
    + "\nON CONFLICT (feeder_id, model_version_id, forecast_origin, horizon_hours) WHERE feeder_id IS NOT NULL"
    + " DO NOTHING RETURNING id"
)


def run_forecast_job(
    db: Session, job: ClaimedJob, settings: Settings, now: datetime | None = None
) -> dict[str, Any]:
    mv = db.get(ModelVersion, int(job.payload["model_version_id"]))
    if mv is None:
        raise NonRetryableError("model version not found")
    if mv.status != "ACTIVE":
        return {"skipped": f"model {mv.id} is {mv.status}"}
    if (
        mv.feeder_id is None
    ):  # GF-11: PBS-level models are retired; their earlier forecasts stay as history
        return {"skipped": f"model {mv.id} is a retired PBS-level model"}
    target = require_trainable(db.get(TargetDefinition, mv.target_definition_id))
    now = now or datetime.now(UTC)
    today = business_today(target.timezone, now)
    _ds, series = subject_dataset(
        db,
        dataset_config_for(target),
        mv.pbs_id,
        mv.feeder_id,
        today - timedelta(days=14),
        today,
        now,
    )
    model = load_model(
        Path(settings.artifact_dir),
        mv.artifact_path,
        mv.artifact_sha256,
        mv.algorithm,
        mv.artifact_format,
    )
    columns = checked_feature_columns(
        mv.feature_spec.get("feature_columns")
    )  # each model predicts with ITS OWN features
    holidays = (
        holiday_context_at(db, now, target.timezone) if HOLIDAY_COLUMN in columns else None
    )  # D-07: the calendar in force NOW
    fo = forecast_from_series(
        model,
        series,
        mv.feature_spec["horizons"],
        pd.Timestamp(now),
        settings.forecast_max_input_age_hours,
        settings.worker_cpu_threads,
        latency_hours=int(
            mv.feature_spec.get("data_latency_hours") or 0
        ),  # the latency it was TRAINED with
        holidays=holidays,
    )
    inserted = skipped_unassigned = 0
    assigned = assigned_hours(db, mv.feeder_id, [ts.to_pydatetime() for _h, ts, _v in fo.rows])
    for horizon, target_ts, predicted in fo.rows:
        if (
            target_ts.to_pydatetime() not in assigned
        ):  # GF-9a: an hour without a PBS assignment counts nowhere
            skipped_unassigned += 1
            continue
        row = db.execute(
            text(_FEEDER_FORECAST_INSERT if mv.feeder_id is not None else _PBS_FORECAST_INSERT),
            {
                "p": mv.pbs_id,
                "f": mv.feeder_id,
                "t": mv.target_definition_id,
                "m": mv.id,
                "g": now,
                "o": fo.origin_ts.to_pydatetime(),
                "ts": target_ts.to_pydatetime(),
                "h": horizon,
                "v": round(predicted, 3),
                "c": now,
                "q": fo.quality_status,
                "hr": holidays.calendar_revision if holidays else None,
                "hc": holidays.coverage_version if holidays else None,
                **bounds_for_insert(
                    settings.forecast_intervals_enabled,
                    (mv.evaluation or {}).get("intervals"),
                    horizon,
                    round(predicted, 3),
                ),
            },
        ).first()
        inserted += int(row is not None)
    db.commit()
    return {
        "model_version_id": mv.id,
        "origin": fo.origin_ts.isoformat(),
        "rows": len(fo.rows),
        "inserted": inserted,
        "skipped_unassigned": skipped_unassigned,
        "holidays": holidays.spec() if holidays else None,
        "quality_status": fo.quality_status,
        "clipped_at_zero": fo.clipped_at_zero,
    }


HANDLERS = {
    "TRAIN": run_training_job,
    "FORECAST": run_forecast_job,
    "ANOMALY_SCAN": run_anomaly_scan_job,
    "MAINTENANCE": run_maintenance_job,
    "DRIFT_CHECK": run_drift_check_job,
}
