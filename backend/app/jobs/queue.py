"""PostgreSQL-backed job queue (FOR UPDATE SKIP LOCKED + leases). All SQL is parameterized.

Guarantees: a job is claimed by exactly one worker; only ONE TRAIN job can be RUNNING (claim query + unique partial
index backstop); a worker that stops heartbeating loses its lease and the job is requeued or failed by recover_expired();
results from a worker that lost its lease are discarded (complete/fail check ownership).
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.jobs.states import MAX_ATTEMPTS, JobType, decide_after_lease_expiry


@dataclass(frozen=True)
class ClaimedJob:
    id: int
    job_type: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int


def enqueue(
    db: Session,
    job_type: JobType,
    payload: dict[str, Any],
    *,
    idempotency_key: str | None = None,
    created_by: int | None = None,
    max_attempts: int | None = None,
) -> tuple[int, bool]:
    """Returns (job_id, created). A repeated idempotency_key returns the existing job and created=False."""
    row = db.execute(
        text("""
INSERT INTO background_jobs (job_type, payload, idempotency_key, created_by, max_attempts)
VALUES (:t, CAST(:p AS jsonb), :k, :u, :m)
ON CONFLICT (idempotency_key) DO NOTHING RETURNING id"""),
        {
            "t": job_type.value,
            "p": json.dumps(payload),
            "k": idempotency_key,
            "u": created_by,
            "m": max_attempts or MAX_ATTEMPTS[job_type],
        },
    ).first()
    if row is not None:
        return int(row[0]), True
    existing = db.execute(
        text("SELECT id FROM background_jobs WHERE idempotency_key = :k"), {"k": idempotency_key}
    ).scalar_one()
    return int(existing), False


_CLAIM = """
WITH cand AS (
  SELECT j.id FROM background_jobs j
  WHERE j.status = 'QUEUED' AND j.scheduled_for <= now() {type_filter}
    AND (j.job_type <> 'TRAIN' OR NOT EXISTS (
          SELECT 1 FROM background_jobs r WHERE r.job_type = 'TRAIN' AND r.status = 'RUNNING'))
  ORDER BY j.scheduled_for, j.id
  LIMIT 1 FOR UPDATE SKIP LOCKED)
UPDATE background_jobs j
SET status = 'RUNNING', locked_by = :w, started_at = coalesce(j.started_at, now()), heartbeat_at = now(),
    lease_expires_at = now() + CAST(:lease AS integer) * INTERVAL '1 second', attempts = j.attempts + 1, error = NULL
FROM cand WHERE j.id = cand.id
RETURNING j.id, j.job_type, j.payload, j.attempts, j.max_attempts"""


def claim_next(
    db: Session, worker_id: str, lease_seconds: int, types: Sequence[JobType] | None = None
) -> ClaimedJob | None:
    sql = _CLAIM.format(type_filter="AND j.job_type IN :types" if types else "")
    stmt = text(sql)
    params: dict[str, Any] = {"w": worker_id, "lease": lease_seconds}
    if types:
        stmt = stmt.bindparams(bindparam("types", expanding=True))
        params["types"] = [t.value for t in types]
    try:
        row = db.execute(stmt, params).first()
    except IntegrityError:
        db.rollback()  # another worker won the single-TRAIN race: nothing claimed
        return None
    if row is None:
        return None
    return ClaimedJob(int(row[0]), row[1], dict(row[2] or {}), int(row[3]), int(row[4]))


def heartbeat(db: Session, job_id: int, worker_id: str, lease_seconds: int) -> bool:
    """Extend the lease. False means this worker no longer owns the job."""
    r = db.execute(
        text("""
UPDATE background_jobs SET heartbeat_at = now(), lease_expires_at = now() + CAST(:lease AS integer) * INTERVAL '1 second'
WHERE id = :id AND locked_by = :w AND status = 'RUNNING' RETURNING id"""),
        {"id": job_id, "w": worker_id, "lease": lease_seconds},
    ).first()
    return r is not None


def complete(db: Session, job_id: int, worker_id: str, result: dict[str, Any]) -> bool:
    r = db.execute(
        text("""
UPDATE background_jobs SET status = 'SUCCEEDED', result = CAST(:r AS jsonb), finished_at = now(),
       locked_by = NULL, lease_expires_at = NULL
WHERE id = :id AND locked_by = :w AND status = 'RUNNING' RETURNING id"""),
        {"id": job_id, "w": worker_id, "r": json.dumps(result, default=str)},
    ).first()
    return r is not None


def fail(
    db: Session, job_id: int, worker_id: str, error: str, retry_delay_seconds: int | None
) -> bool:
    """retry_delay_seconds=None marks the job FAILED; otherwise it is requeued after the delay."""
    if retry_delay_seconds is None:
        sql = """UPDATE background_jobs SET status = 'FAILED', error = :e, finished_at = now(), locked_by = NULL,
                        lease_expires_at = NULL WHERE id = :id AND locked_by = :w AND status = 'RUNNING' RETURNING id"""
        params: dict[str, Any] = {"id": job_id, "w": worker_id, "e": error[:2000]}
    else:
        sql = """UPDATE background_jobs SET status = 'QUEUED', error = :e, locked_by = NULL, lease_expires_at = NULL,
                        scheduled_for = now() + CAST(:d AS integer) * INTERVAL '1 second'
                 WHERE id = :id AND locked_by = :w AND status = 'RUNNING' RETURNING id"""
        params = {"id": job_id, "w": worker_id, "e": error[:2000], "d": retry_delay_seconds}
    return db.execute(text(sql), params).first() is not None


def recover_expired(db: Session) -> list[tuple[int, str, str]]:
    """Restart recovery: RUNNING jobs whose lease expired are requeued (attempts left) or failed.
    Returns [(job_id, job_type, 'REQUEUE'|'FAIL')]."""
    rows = db.execute(
        text("""
SELECT id, job_type, attempts, max_attempts FROM background_jobs
WHERE status = 'RUNNING' AND lease_expires_at < now() FOR UPDATE SKIP LOCKED""")
    ).all()
    out: list[tuple[int, str, str]] = []
    for job_id, job_type, attempts, max_attempts in rows:
        action = decide_after_lease_expiry(int(attempts), int(max_attempts))
        if action == "REQUEUE":
            db.execute(
                text("""UPDATE background_jobs SET status = 'QUEUED', locked_by = NULL, heartbeat_at = NULL,
                               lease_expires_at = NULL, scheduled_for = now(), error = 'worker lease expired; requeued'
                               WHERE id = :id"""),
                {"id": job_id},
            )
        else:
            db.execute(
                text("""UPDATE background_jobs SET status = 'FAILED', locked_by = NULL, lease_expires_at = NULL,
                               finished_at = now(), error = 'worker lease expired; attempts exhausted' WHERE id = :id"""),
                {"id": job_id},
            )
        out.append((int(job_id), job_type, action))
    return out


def touch_worker(
    db: Session,
    worker_id: str,
    types: Sequence[str],
    current_job_id: int | None,
    info: dict[str, Any] | None = None,
) -> None:
    db.execute(
        text("""
INSERT INTO worker_status (worker_id, job_types, last_seen_at, current_job_id, info)
VALUES (:w, :t, now(), :j, CAST(:i AS jsonb))
ON CONFLICT (worker_id) DO UPDATE SET last_seen_at = now(), current_job_id = :j, job_types = :t, info = CAST(:i AS jsonb)"""),
        {"w": worker_id, "t": ",".join(types), "j": current_job_id, "i": json.dumps(info or {})},
    )
