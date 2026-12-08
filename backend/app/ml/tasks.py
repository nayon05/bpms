"""Worker task handlers (DB + ML glue; no FastAPI). Each handler gets its own Session and commits its own work.

Training: re-check the approval gate -> dataset as of a recorded cutoff -> rolling-origin evaluation -> final fit ->
checksummed artifact -> register a CANDIDATE. It NEVER promotes.
Forecast: load the ACTIVE model (checksum verified) -> data as known now -> forecast -> idempotent insert.
"""
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import Settings
from app.features.audit import service as audit
from app.features.anomalies.scan import run_anomaly_scan_job
from app.features.forecasting.drift_job import run_drift_check_job
from app.features.forecasting.scoring import dataset_config_for
from app.features.maintenance.purge import run_maintenance_job
from app.ml.intervals import bounds_for_insert
from app.core.context import RequestContext
from app.features.forecasting.models import ModelVersion, TargetDefinition, TrainingRun
from app.jobs.queue import ClaimedJob
from app.jobs.states import NonRetryableError
from app.ml import quality
from app.ml.artifacts import load_model, safe_artifact_path, save_model
from app.ml.evaluation import EvalConfig
from app.ml.extract import build_dataset
from app.ml.features import series_from_dataset
from app.ml.gate import require_trainable
from app.ml.pipeline import forecast_from_series, train_candidate
from app.shared.timezone import business_today

log = logging.getLogger("bpms.worker")
ALLOWED_EVAL_OVERRIDES = {"max_folds", "min_train_days", "test_days", "step_days", "min_train_rows", "horizons"}
WORKER_CTX = RequestContext(user_agent="worker")


def eval_config_for(run: TrainingRun, settings: Settings) -> EvalConfig:
    over = {k: v for k, v in (run.config or {}).get("eval_overrides", {}).items() if k in ALLOWED_EVAL_OVERRIDES}
    if "horizons" in over:
        over["horizons"] = tuple(over["horizons"])
    return EvalConfig(model_name=run.model_name, n_jobs=settings.worker_cpu_threads,
                      data_latency_hours=settings.forecast_data_latency_hours, **over)


def sync_run_with_job(db: Session, job_id: int, action: str, error: str | None = None) -> None:
    """Keep ml_training_runs consistent when the queue requeues or fails its job (retry, crash recovery)."""
    if action == "REQUEUE":
        db.execute(text("UPDATE ml_training_runs SET status = 'QUEUED', started_at = NULL, error = :e "
                        "WHERE job_id = :j AND status IN ('QUEUED', 'RUNNING')"), {"j": job_id, "e": error})
    elif action == "FAIL":
        db.execute(text("UPDATE ml_training_runs SET status = 'FAILED', finished_at = now(), error = :e "
                        "WHERE job_id = :j AND status IN ('QUEUED', 'RUNNING')"),
                   {"j": job_id, "e": (error or "job failed")[:2000]})


def run_training_job(db: Session, job: ClaimedJob, settings: Settings) -> dict[str, Any]:
    run = db.get(TrainingRun, int(job.payload["run_id"]), with_for_update=True)
    if run is None:
        raise NonRetryableError("training run not found")
    if run.status == "SUCCEEDED":
        return {"skipped": "run already succeeded"}
    run.status, run.started_at, run.error = "RUNNING", datetime.now(UTC), None
    db.commit()

    target = require_trainable(db.get(TargetDefinition, run.target_definition_id))  # second gate (the first one is at request time); AppError => no retry
    as_of = datetime.now(UTC)
    run.data_cutoff = as_of
    ds = build_dataset(db, dataset_config_for(target), [run.pbs_id], run.date_from, run.date_to, as_of)
    run.dataset_hash = ds.meta["dataset_hash"]
    run.quality = quality.summarize(ds.frame, ds.coverage_changes)
    series = series_from_dataset(ds.frame, run.pbs_id)
    cfg = eval_config_for(run, settings)
    out = train_candidate(series, cfg)

    base = Path(settings.artifact_dir)
    rel, sha, fmt = save_model(base, f"{run.target_definition_id}/{run.pbs_id}", run.model_name, out.model)
    try:
        ev = out.evaluation
        best = ev["best_baseline"]
        mv = ModelVersion(
            target_definition_id=run.target_definition_id, pbs_id=run.pbs_id, training_run_id=run.id,
            algorithm=run.model_name, artifact_path=rel, artifact_sha256=sha, artifact_format=fmt,
            feature_spec={"feature_columns": out.feature_columns, "horizons": out.horizons,
                          "hour_convention": target.hour_convention, "timezone": target.timezone,
                          "feeder_aggregation": target.feeder_aggregation, "eligible_statuses": target.eligible_statuses,
                          "target_spec": target.spec, "partial_policy": "drop", "n_train_rows": out.n_train_rows,
                          "last_target_ts": out.last_target_ts,
                          "data_latency_hours": out.data_latency_hours,
                          "assumptions": ["origin interval value is available at forecast time (no data-entry latency)"] if not out.data_latency_hours
                          else [f"entries arrive {out.data_latency_hours} h late (configured); forecasts start {out.data_latency_hours} h after the last entered hour"]},
            hyperparameters=out.hyperparameters, dataset_hash=run.dataset_hash, data_cutoff=as_of, evaluation=ev)
        db.add(mv)
        run.metrics = {"candidate": ev["candidate"], "best_baseline": best, "n_folds_used": ev["n_folds_used"],
                       "improvement_vs_best_baseline_pct": ev["comparison"][best]["relative_improvement_pct"] if best else None,
                       "limitations": ev["limitations"]}
        run.status, run.finished_at = "SUCCEEDED", datetime.now(UTC)
        db.flush()
        audit.record(db, WORKER_CTX, actor_user_id=run.requested_by, action="model.train_completed",
                     entity_type="ml_training_run", entity_id=run.id,
                     new={"model_version_id": mv.id, "dataset_hash": run.dataset_hash, "status": "CANDIDATE"})
        db.commit()
    except Exception:
        db.rollback()
        try:  # do not leave an orphan artifact behind a failed registration
            safe_artifact_path(base, rel).unlink(missing_ok=True)
        except OSError:  # pragma: no cover
            log.warning("could not remove orphan artifact %s", rel)
        raise
    return {"model_version_id": mv.id, "run_id": run.id}


def run_forecast_job(db: Session, job: ClaimedJob, settings: Settings, now: datetime | None = None) -> dict[str, Any]:
    mv = db.get(ModelVersion, int(job.payload["model_version_id"]))
    if mv is None:
        raise NonRetryableError("model version not found")
    if mv.status != "ACTIVE":
        return {"skipped": f"model {mv.id} is {mv.status}"}
    target = require_trainable(db.get(TargetDefinition, mv.target_definition_id))
    now = now or datetime.now(UTC)
    today = business_today(target.timezone, now)
    ds = build_dataset(db, dataset_config_for(target), [mv.pbs_id], today - timedelta(days=14), today, now)
    series = series_from_dataset(ds.frame, mv.pbs_id)
    model = load_model(Path(settings.artifact_dir), mv.artifact_path, mv.artifact_sha256, mv.algorithm, mv.artifact_format)
    fo = forecast_from_series(model, series, mv.feature_spec["horizons"], pd.Timestamp(now),
                              settings.forecast_max_input_age_hours, settings.worker_cpu_threads,
                              latency_hours=int(mv.feature_spec.get("data_latency_hours") or 0))   # the latency it was TRAINED with
    inserted = 0
    for horizon, target_ts, predicted in fo.rows:
        row = db.execute(text("""
INSERT INTO power_forecasts (pbs_id, target_definition_id, model_version_id, generated_at, forecast_origin, target_ts,
                             horizon_hours, predicted_mw, input_cutoff, data_quality_status,
                             lower_mw, upper_mw, interval_level)
VALUES (:p, :t, :m, :g, :o, :ts, :h, :v, :c, :q, :lo, :up, :lv)
ON CONFLICT (pbs_id, model_version_id, forecast_origin, horizon_hours) DO NOTHING RETURNING id"""),
                         {"p": mv.pbs_id, "t": mv.target_definition_id, "m": mv.id, "g": now,
                          "o": fo.origin_ts.to_pydatetime(), "ts": target_ts.to_pydatetime(), "h": horizon,
                          "v": round(predicted, 3), "c": now, "q": fo.quality_status,
                          **bounds_for_insert(settings.forecast_intervals_enabled, (mv.evaluation or {}).get("intervals"),
                                              horizon, round(predicted, 3))}).first()
        inserted += int(row is not None)
    db.commit()
    return {"model_version_id": mv.id, "origin": fo.origin_ts.isoformat(), "rows": len(fo.rows), "inserted": inserted,
            "quality_status": fo.quality_status, "clipped_at_zero": fo.clipped_at_zero}


HANDLERS = {"TRAIN": run_training_job, "FORECAST": run_forecast_job, "ANOMALY_SCAN": run_anomaly_scan_job,
            "MAINTENANCE": run_maintenance_job, "DRIFT_CHECK": run_drift_check_job}
