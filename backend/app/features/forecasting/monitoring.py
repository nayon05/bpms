from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import Settings
from app.ml.drift_check import advice_text, clean_findings, monitoring_state, summarize
from app.ml.health import evaluate_health

_LATEST_DRIFT_ROWS = """
SELECT model_version_id, pbs_id, feeder_id, check_date, window_start, window_end, result_status, n_forecasts, n_matched, findings, error, checked_at
FROM model_drift_checks
WHERE check_date = (SELECT max(check_date) FROM model_drift_checks)
ORDER BY model_version_id"""


def drift_status(db: Session, settings: Settings, now: datetime) -> dict[str, Any]:
    """The scheduled drift monitoring section. `state` says whether the CHECK ITSELF can be trusted (never run / ok / stale / failed); it is
    independent of the findings, so an empty list of findings is never presented as healthy monitoring."""
    jobs_seen = (
        int(
            db.execute(
                text("SELECT count(*) FROM background_jobs WHERE job_type = 'DRIFT_CHECK'")
            ).scalar_one()
        )
        > 0
    )
    last_ok = db.execute(
        text(
            "SELECT max(finished_at) FROM background_jobs WHERE job_type = 'DRIFT_CHECK' AND status = 'SUCCEEDED'"
        )
    ).scalar_one()
    last = db.execute(
        text(
            "SELECT status, finished_at, error, coalesce(finished_at, started_at, created_at) AS at FROM background_jobs "
            "WHERE job_type = 'DRIFT_CHECK' ORDER BY id DESC LIMIT 1"
        )
    ).first()
    rows = [dict(r) for r in db.execute(text(_LATEST_DRIFT_ROWS)).mappings()]
    stale_after = settings.drift_check_interval_hours * 2
    state = monitoring_state(
        jobs_seen=jobs_seen,
        last_success_at=last_ok,
        last_job_status=last.status if last else None,
        last_job_finished_at=last.finished_at if last else None,
        now=now,
        stale_after_hours=stale_after,
    )
    for r in rows:
        r["findings"] = clean_findings(r["findings"])
    window = {"start": rows[0]["window_start"], "end": rows[0]["window_end"]} if rows else None
    shown = [
        {
            k: r[k]
            for k in (
                "model_version_id",
                "pbs_id",
                "feeder_id",
                "result_status",
                "n_forecasts",
                "n_matched",
                "findings",
                "error",
            )
        }
        for r in rows
    ]
    return {
        "state": state,
        "interval_hours": settings.drift_check_interval_hours,
        "stale_after_hours": stale_after,
        "last_success_at": last_ok,
        "last_attempt_at": last.at if last else None,
        "last_job_status": last.status if last else None,
        "last_job_error": (last.error or "")[:300] if last and last.status == "FAILED" else None,
        "check_date": rows[0]["check_date"] if rows else None,
        "window": window,
        "advisory_note": advice_text(),
        **summarize(shown),
    }


def pipeline_status(db: Session, settings: Settings, now: datetime | None = None) -> dict[str, Any]:
    """Last successful runs, queue state, worker liveness and alerts (pure alert rules in app.ml.health)."""
    now = now or datetime.now(UTC)

    def one(sql: str, **p: Any) -> Any:
        return db.execute(text(sql), p).scalar_one()

    active = int(one("SELECT count(*) FROM ml_model_versions WHERE status = 'ACTIVE'"))
    last_f = one(
        "SELECT max(finished_at) FROM background_jobs WHERE job_type = 'FORECAST' AND status = 'SUCCEEDED'"
    )
    last_t = one(
        "SELECT max(finished_at) FROM background_jobs WHERE job_type = 'TRAIN' AND status = 'SUCCEEDED'"
    )
    last_a = one(
        "SELECT max(finished_at) FROM background_jobs WHERE job_type = 'ANOMALY_SCAN' AND status = 'SUCCEEDED'"
    )
    anomaly_seen = (
        int(one("SELECT count(*) FROM background_jobs WHERE job_type = 'ANOMALY_SCAN'")) > 0
    )
    queued = int(
        one(
            "SELECT count(*) FROM background_jobs WHERE status = 'QUEUED' AND scheduled_for <= now()"
        )
    )
    oldest = one(
        "SELECT min(scheduled_for) FROM background_jobs WHERE status = 'QUEUED' AND scheduled_for <= now()"
    )
    failed = int(
        one(
            "SELECT count(*) FROM background_jobs WHERE status = 'FAILED' AND finished_at > :t",
            t=now - timedelta(hours=24),
        )
    )
    drift = drift_status(db, settings, now)
    workers = db.execute(
        text(
            "SELECT worker_id, job_types, last_seen_at, current_job_id FROM worker_status "
            "ORDER BY last_seen_at DESC"
        )
    ).all()
    dead_after = settings.worker_poll_seconds * 6 + settings.worker_heartbeat_seconds
    alerts = evaluate_health(
        now=now,
        active_models=active,
        last_forecast_success=last_f,
        last_train_success=last_t,
        workers_last_seen=[w.last_seen_at for w in workers],
        queued_jobs=queued,
        oldest_queued=oldest,
        failed_last_24h=failed,
        stale_after_minutes=settings.forecast_stale_after_minutes,
        worker_dead_after_seconds=dead_after,
        anomaly_scans_seen=anomaly_seen,
        last_anomaly_scan_success=last_a,
        anomaly_stale_after_minutes=settings.anomaly_scan_interval_minutes * 3,  # 3 missed runs
        drift_state=drift["state"],
        drift_models_with_warnings=drift["models_with_warnings"],
    )
    return {
        "as_of": now,
        "active_models": active,
        "last_forecast_success": last_f,
        "last_train_success": last_t,
        "last_anomaly_scan_success": last_a,
        "queue": {"queued_ready": queued, "oldest_ready_since": oldest, "failed_last_24h": failed},
        "workers": [
            {
                "worker_id": w.worker_id,
                "job_types": w.job_types,
                "last_seen_at": w.last_seen_at,
                "current_job_id": w.current_job_id,
            }
            for w in workers
        ],
        "drift": drift,
        "alerts": alerts,
        "healthy": not any(a["severity"] in ("critical", "warning") for a in alerts),
    }
