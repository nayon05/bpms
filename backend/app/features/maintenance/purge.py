"""The MAINTENANCE job: retention purges (see app.jobs.retention for what may and may not be deleted).

Every statement is a plain DELETE with bound parameters and a predicate that makes a repeat a no-op, so a retry
after a crash is safe. Forecast deletion is done in committed batches so a large backlog never holds one huge
transaction (or its locks) open.
"""

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from sqlalchemy import text
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.context import RequestContext
from app.features.audit import service as audit
from app.jobs.queue import ClaimedJob
from app.jobs.retention import RetentionPolicy, compute_cutoffs
from app.jobs.states import NonRetryableError
from app.ml.artifact_cleanup import MIN_ORPHAN_DAYS, delete_orphans, plan_cleanup, scan_artifacts

log = logging.getLogger(__name__)
WORKER_CTX = RequestContext(user_agent="worker")
FORECAST_BATCH = 10_000
MAX_FORECAST_BATCHES = 1_000  # 10 million rows per run; the next run continues


def _count(result: object) -> int:
    return int(cast("CursorResult[Any]", result).rowcount or 0)


def policy_from_settings(settings: Settings) -> RetentionPolicy:
    return RetentionPolicy(
        refresh_token_days=settings.retain_refresh_token_days,
        job_days=settings.retain_job_days,
        failed_job_days=settings.retain_failed_job_days,
        worker_days=settings.retain_worker_status_days,
        forecast_days=settings.forecast_retention_days,
        orphan_artifact_days=settings.orphan_artifact_days,
    )


def purge_refresh_tokens(db: Session, expired_before: datetime) -> int:
    return _count(
        db.execute(text("DELETE FROM refresh_tokens WHERE expires_at < :c"), {"c": expired_before})
    )


def purge_jobs(db: Session, succeeded_before: datetime, failed_before: datetime) -> int:
    """Finished jobs only; a job that a training run references is evidence and is never deleted."""
    return _count(
        db.execute(
            text(
                "DELETE FROM background_jobs j "
                "WHERE ((j.status = 'SUCCEEDED' AND j.finished_at < :ok) "
                "    OR (j.status IN ('FAILED', 'CANCELLED') AND j.finished_at < :bad)) "
                "AND NOT EXISTS (SELECT 1 FROM ml_training_runs r WHERE r.job_id = j.id)"
            ),
            {"ok": succeeded_before, "bad": failed_before},
        )
    )


def purge_workers(db: Session, seen_before: datetime) -> int:
    return _count(
        db.execute(text("DELETE FROM worker_status WHERE last_seen_at < :c"), {"c": seen_before})
    )


def purge_forecasts(
    db: Session,
    target_before: datetime,
    *,
    batch: int = FORECAST_BATCH,
    max_batches: int = MAX_FORECAST_BATCHES,
) -> int:
    total = 0
    for _ in range(max_batches):
        n = _count(
            db.execute(
                text(
                    "DELETE FROM power_forecasts WHERE id IN "
                    "(SELECT id FROM power_forecasts WHERE target_ts < :c ORDER BY id LIMIT :n)"
                ),
                {"c": target_before, "n": batch},
            )
        )
        db.commit()
        total += n
        if n < batch:
            break
    return total


def cleanup_artifacts(db: Session, base: Path, now: datetime, grace_days: int) -> dict[str, Any]:
    """Find (and, only if grace_days > 0, delete) model files that no model version refers to. See app.ml.artifact_cleanup."""
    if not base.is_dir():
        return {"skipped": "artifact directory does not exist on this host"}
    referenced = {
        str(r[0]) for r in db.execute(text("SELECT artifact_path FROM ml_model_versions")).all()
    }
    plan = plan_cleanup(scan_artifacts(base), referenced, now, grace_days or MIN_ORPHAN_DAYS)
    deleted = freed = 0
    if grace_days and plan.refused is None:
        deleted, freed = delete_orphans(base, plan.orphans)
        for info in plan.orphans:
            log.info("maintenance: removed orphan model file %s", info.relative)
    return {
        "mode": "delete" if grace_days else "report_only",
        "orphans_found": plan.orphans_total,
        "orphan_bytes": plan.orphan_bytes,
        "protected_recent": plan.protected_recent,
        "refused": plan.refused,
        "deleted": deleted,
        "deleted_bytes": freed,
    }


def run_maintenance_job(
    db: Session, job: ClaimedJob, settings: Settings, now: datetime | None = None
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    try:
        cut = compute_cutoffs(policy_from_settings(settings), now)
    except ValueError as exc:  # a bad configuration cannot be fixed by retrying
        raise NonRetryableError(f"invalid retention settings: {exc}") from exc
    deleted: dict[str, int | None] = {
        "refresh_tokens": purge_refresh_tokens(db, cut.refresh_tokens_expired_before),
        "jobs": purge_jobs(db, cut.jobs_succeeded_before, cut.jobs_failed_before),
        "worker_status": purge_workers(db, cut.workers_seen_before),
        "forecasts": None,  # None = not purged (retention disabled)
    }
    db.commit()
    if cut.forecasts_target_before is not None:
        deleted["forecasts"] = purge_forecasts(db, cut.forecasts_target_before)
    artifacts = cleanup_artifacts(
        db, Path(settings.artifact_dir), now, settings.orphan_artifact_days
    )
    summary = {
        "deleted": deleted,
        "artifacts": artifacts,
        "forecast_retention_days": settings.forecast_retention_days or None,
        "ran_at": now.isoformat(),
    }
    audit.record(
        db,
        WORKER_CTX,
        actor_user_id=None,
        action="maintenance.purge_completed",
        entity_type="maintenance",
        entity_id=job.id,
        new=summary,
    )
    db.commit()
    log.info("maintenance: %s", summary)
    return summary
