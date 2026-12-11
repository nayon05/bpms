"""Worker process: python -m workers.main [--types TRAIN FORECAST] [--once]

Runs separately from the API (same server for now; movable later: it only needs the database and the artifact
directory). Recommended on one server: one worker with --types FORECAST (never starved by long training) and one with
--types TRAIN. Thread counts are capped BEFORE numeric libraries are imported.
"""

import os

_THREADS = os.environ.get("WORKER_CPU_THREADS", "2")
for _var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_var, _THREADS)

import argparse  # noqa: E402
import logging  # noqa: E402
import signal  # noqa: E402
import socket  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402
import uuid  # noqa: E402
from collections.abc import Callable, Sequence  # noqa: E402
from datetime import UTC, datetime  # noqa: E402
from typing import Any  # noqa: E402

from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

import app.models  # noqa: E402, F401  (registers all ORM tables on Base.metadata)
from app.config import Settings, get_settings  # noqa: E402
from app.core.logging import configure_logging  # noqa: E402
from app.database import get_engine  # noqa: E402
from app.jobs import queue  # noqa: E402
from app.jobs.schedule import is_due  # noqa: E402
from app.jobs.scheduler import (  # noqa: E402
    schedule_anomaly_scans,
    schedule_drift_checks,
    schedule_forecasts,
    schedule_maintenance,
)
from app.jobs.states import JobType, decide_after_failure  # noqa: E402
from app.ml import tasks  # noqa: E402
from app.ml.artifacts import permissions_warning  # noqa: E402

log = logging.getLogger("bpms.worker")
SessionFactory = Callable[[], Session]


class Heartbeat(threading.Thread):
    """Extends the job lease from a separate session while the (CPU-bound) handler runs."""

    def __init__(
        self, sf: SessionFactory, job_id: int, worker_id: str, lease: int, interval: float
    ) -> None:
        super().__init__(daemon=True)
        self.sf, self.job_id, self.worker_id, self.lease, self.interval = (
            sf,
            job_id,
            worker_id,
            lease,
            interval,
        )
        self._stop_event = threading.Event()

    def run(self) -> None:
        while not self._stop_event.wait(self.interval):
            try:
                with self.sf() as db:
                    owned = queue.heartbeat(db, self.job_id, self.worker_id, self.lease)
                    db.commit()
                if not owned:
                    log.warning("job %s: lease lost; result will be discarded", self.job_id)
                    return
            except Exception:  # noqa: BLE001 - a missed heartbeat must not kill the worker
                log.exception("heartbeat failed for job %s", self.job_id)

    def stop(self) -> None:
        self._stop_event.set()
        self.join(timeout=5)


def process_one(
    sf: SessionFactory,
    worker_id: str,
    settings: Settings,
    types: Sequence[JobType] | None = None,
    heartbeat: bool = True,
) -> bool:
    """Recover expired leases, claim one job, run it, record the outcome. Returns True if a job was processed."""
    with sf() as db:
        for job_id, _jtype, action in queue.recover_expired(db):
            log.warning("recovered job %s after lease expiry: %s", job_id, action)
            tasks.sync_run_with_job(db, job_id, action, "worker lease expired")
        queue.touch_worker(db, worker_id, [t.value for t in types] if types else ["ALL"], None)
        db.commit()
    with sf() as db:
        job = queue.claim_next(db, worker_id, settings.worker_lease_seconds, types)
        db.commit()
    if job is None:
        return False
    log.info(
        "job %s (%s) attempt %s/%s started", job.id, job.job_type, job.attempts, job.max_attempts
    )
    hb = (
        Heartbeat(
            sf, job.id, worker_id, settings.worker_lease_seconds, settings.worker_heartbeat_seconds
        )
        if heartbeat
        else None
    )
    if hb:
        hb.start()
    try:
        with sf() as db:
            result: dict[str, Any] = tasks.HANDLERS[job.job_type](db, job, settings) or {}
        with sf() as db:
            owned = queue.complete(db, job.id, worker_id, result)
            db.commit()
        if not owned:
            log.warning("job %s finished but its lease was lost; outcome discarded", job.id)
    except Exception as exc:  # noqa: BLE001
        log.exception("job %s failed", job.id)
        message = f"{type(exc).__name__}: {exc}"
        action, delay = decide_after_failure(
            JobType(job.job_type), job.attempts, job.max_attempts, exc
        )
        with sf() as db:
            queue.fail(db, job.id, worker_id, message, delay if action == "RETRY" else None)
            tasks.sync_run_with_job(db, job.id, "REQUEUE" if action == "RETRY" else "FAIL", message)
            db.commit()
    finally:
        if hb:
            hb.stop()
    return True


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="BPMS background worker")
    ap.add_argument("--types", nargs="+", choices=[t.value for t in JobType], default=None)
    ap.add_argument("--once", action="store_true", help="process available jobs once and exit")
    args = ap.parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level)
    types = [JobType(t) for t in args.types] if args.types else None
    sf: SessionFactory = sessionmaker(bind=get_engine(), expire_on_commit=False)
    worker_id = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())  # finish the current job, then exit
    scheduling = types is None or JobType.FORECAST in types
    scheduling_anomalies = types is None or JobType.ANOMALY_SCAN in types
    scheduling_maintenance = types is None or JobType.MAINTENANCE in types
    scheduling_drift = types is None or JobType.DRIFT_CHECK in types
    last_schedule: datetime | None = None
    last_anomaly_schedule: datetime | None = None
    last_maintenance_schedule: datetime | None = None
    last_drift_schedule: datetime | None = None
    log.info("worker %s started (types=%s)", worker_id, args.types or "ALL")
    notice = permissions_warning(sys.platform, str(settings.artifact_dir))
    if notice:
        log.warning(notice)
    while not stop.is_set():
        now = datetime.now(UTC)
        if scheduling and is_due(last_schedule, now, settings.forecast_schedule_interval_minutes):
            with sf() as db:
                n = schedule_forecasts(db, now)
                db.commit()
            last_schedule = now
            log.info("scheduler: %s forecast job(s) enqueued", n)
        if scheduling_anomalies and is_due(
            last_anomaly_schedule, now, settings.anomaly_scan_interval_minutes
        ):
            with sf() as db:
                n = schedule_anomaly_scans(db, now)
                db.commit()
            last_anomaly_schedule = now
            log.info("scheduler: %s anomaly scan job(s) enqueued", n)
        if scheduling_maintenance and is_due(
            last_maintenance_schedule, now, settings.maintenance_interval_hours * 60
        ):
            with sf() as db:
                n = schedule_maintenance(db, now)
                db.commit()
            last_maintenance_schedule = now
            log.info("scheduler: %s maintenance job(s) enqueued", n)
        if scheduling_drift and is_due(
            last_drift_schedule, now, settings.drift_check_interval_hours * 60
        ):
            with sf() as db:
                n = schedule_drift_checks(db, now)
                db.commit()
            last_drift_schedule = now
            log.info("scheduler: %s drift check job(s) enqueued", n)
        if process_one(sf, worker_id, settings, types):
            continue
        if args.once:
            break
        stop.wait(settings.worker_poll_seconds)
    log.info("worker %s stopped", worker_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
