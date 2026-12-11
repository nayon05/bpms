from datetime import datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.jobs import queue
from app.jobs.schedule import (
    anomaly_job_key,
    drift_check_date,
    drift_check_job_key,
    forecast_job_key,
    maintenance_job_key,
)
from app.jobs.states import JobType


def schedule_forecasts(db: Session, now: datetime) -> int:
    """Enqueue one FORECAST job per ACTIVE FEEDER model for this UTC hour (GF-11: PBS-level models are retired and never
    forecast). Idempotent: repeating within the hour is a no-op."""
    created = 0
    for (model_id,) in db.execute(
        text(
            "SELECT id FROM ml_model_versions WHERE status = 'ACTIVE' AND feeder_id IS NOT NULL ORDER BY id"
        )
    ).all():
        _, was_created = queue.enqueue(
            db,
            JobType.FORECAST,
            {"model_version_id": int(model_id)},
            idempotency_key=forecast_job_key(int(model_id), now),
        )
        created += int(was_created)
    return created


def schedule_anomaly_scans(db: Session, now: datetime) -> int:
    """Enqueue one ANOMALY_SCAN job for this UTC hour. Idempotent: repeating within the hour is a no-op."""
    _, created = queue.enqueue(db, JobType.ANOMALY_SCAN, {}, idempotency_key=anomaly_job_key(now))
    return int(created)


def schedule_maintenance(db: Session, now: datetime) -> int:
    """Enqueue one MAINTENANCE job for this UTC day. Idempotent: repeating within the day is a no-op."""
    _, created = queue.enqueue(
        db, JobType.MAINTENANCE, {}, idempotency_key=maintenance_job_key(now)
    )
    return int(created)


def schedule_drift_checks(db: Session, now: datetime) -> int:
    """Enqueue one DRIFT_CHECK job for this UTC day. Idempotent: repeating within the day (restart, second worker) is a no-op."""
    _, created = queue.enqueue(
        db,
        JobType.DRIFT_CHECK,
        {"check_date": drift_check_date(now)},
        idempotency_key=drift_check_job_key(now),
    )
    return int(created)
