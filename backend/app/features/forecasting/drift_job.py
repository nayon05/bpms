"""The DRIFT_CHECK worker job: scheduled, ADVISORY comparison of each model's live behaviour with its own training evaluation.

Reuses app.ml.drift (the detector) and scoring.score_subject_window (each model scored on its own subject: a feeder, or a retired PBS
model's PBS; GF-11, migration 0041); it adds no
algorithm of its own. It ONLY inserts rows into model_drift_checks: it never changes a model's status, blocks a forecast, enqueues training
or edits a forecast or an entry (pinned by tests/unit/test_drift_job.py).

Idempotency: the check is keyed (model_version_id, check_date) where check_date comes from the job payload (the UTC day the scheduler
chose), so a retry, a duplicate job or a second worker lands on the same row. An assessed result is final (database trigger); a
CHECK_FAILED placeholder is replaced by a later successful attempt.

Scope: every model with at least one forecast whose target hour falls in the window (ACTIVE or not: history still being scored matters),
plus every ACTIVE model, which is recorded as NO_SCORED_FORECASTS / NO_TRAINING_BASELINE when it has nothing to assess, never as healthy.
"""

import json
import logging
from dataclasses import asdict
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import Settings
from app.features.forecasting.models import ModelVersion
from app.features.forecasting.scoring import drift_policy, score_subject_window, window_bounds
from app.jobs.queue import ClaimedJob
from app.jobs.states import NonRetryableError, is_retryable
from app.ml import drift
from app.ml.drift_check import (
    DETECTOR_VERSION,
    check_window,
    failed_row,
    no_forecast_findings,
    row_for,
)

log = logging.getLogger("bpms.worker")

_MODELS = """
SELECT mv.id FROM ml_model_versions mv
-- every ACTIVE model (GF-11: a retired PBS-level model that is still ACTIVE never forecasts again, so it is honestly reported as
-- having no scored forecasts) and every model that forecast in the window, whatever its subject
WHERE mv.status = 'ACTIVE'
   OR EXISTS (SELECT 1 FROM power_forecasts f WHERE f.model_version_id = mv.id AND f.target_ts >= :t0 AND f.target_ts < :t1)
ORDER BY mv.id"""

# A successful retry may replace a CHECK_FAILED placeholder; an assessed row is never touched (and the trigger enforces it).
_UPSERT = """
INSERT INTO model_drift_checks (model_version_id, target_definition_id, pbs_id, feeder_id, job_id, check_date, window_start, window_end,
                                result_status, n_forecasts, n_matched, n_interval, live_metrics, findings, policy,
                                detector_version, error)
VALUES (:m, :t, :p, :f, :j, :cd, :ws, :we, :st, :nf, :nm, :ni, CAST(:lm AS jsonb), CAST(:fi AS jsonb), CAST(:po AS jsonb), :dv, :er)
ON CONFLICT (model_version_id, check_date) DO UPDATE SET
  job_id = EXCLUDED.job_id, window_start = EXCLUDED.window_start, window_end = EXCLUDED.window_end, checked_at = now(),
  result_status = EXCLUDED.result_status, n_forecasts = EXCLUDED.n_forecasts, n_matched = EXCLUDED.n_matched,
  n_interval = EXCLUDED.n_interval, live_metrics = EXCLUDED.live_metrics, findings = EXCLUDED.findings,
  policy = EXCLUDED.policy, detector_version = EXCLUDED.detector_version, error = EXCLUDED.error
WHERE model_drift_checks.result_status = 'CHECK_FAILED'
RETURNING id"""


def _check_date(job: ClaimedJob, now: datetime) -> date:
    raw = (job.payload or {}).get("check_date")
    if raw is None:
        return now.astimezone(UTC).date()
    try:
        return date.fromisoformat(str(raw))
    except ValueError as exc:
        raise NonRetryableError("drift check payload has an invalid check_date") from exc


def _store(
    db: Session,
    mv: ModelVersion,
    job_id: int,
    check_date: date,
    d_from: date,
    d_to: date,
    row: dict[str, Any],
    policy_snapshot: dict[str, Any],
) -> bool:
    got = db.execute(
        text(_UPSERT),
        {
            "m": mv.id,
            "t": mv.target_definition_id,
            "p": mv.pbs_id,
            "f": mv.feeder_id,
            "j": job_id,
            "cd": check_date,
            "ws": d_from,
            "we": d_to,
            "st": row["result_status"],
            "nf": row["n_forecasts"],
            "nm": row["n_matched"],
            "ni": row["n_interval"],
            "lm": json.dumps(row["live_metrics"]),
            "fi": json.dumps(row["findings"]),
            "po": json.dumps(policy_snapshot),
            "dv": DETECTOR_VERSION,
            "er": row.get("error"),
        },
    ).first()
    return got is not None


def assess_one(
    db: Session, settings: Settings, mv: ModelVersion, d_from: date, d_to: date, now: datetime
) -> dict[str, Any]:
    """The row to store for one model (no writes)."""
    policy = drift_policy(settings)
    # the model's own subject (a feeder; or a retired PBS model's PBS), scored by the same function the accuracy view uses
    groups, _pending = score_subject_window(
        db,
        settings,
        d_from,
        d_to,
        now,
        pbs=mv.pbs_id,
        feeder_id=mv.feeder_id,
        model_version_id=mv.id,
        target_definition_id=mv.target_definition_id,
    )
    if not groups:
        return row_for(mv.id, no_forecast_findings(mv.id, mv.evaluation, policy.min_matched), None)
    findings = drift.assess_groups(groups, {mv.id: mv.evaluation}, policy)
    overall = next(
        (
            g
            for g in groups
            if g.get("horizon_hours") is None and int(g["model_version_id"]) == mv.id
        ),
        None,
    )
    return row_for(mv.id, findings, overall)


def run_drift_check_job(
    db: Session, job: ClaimedJob, settings: Settings, now: datetime | None = None
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    policy = drift_policy(settings)
    problems = policy.problems()
    if problems:
        raise NonRetryableError("invalid drift policy: " + "; ".join(problems))
    check_date = _check_date(job, now)
    d_from, d_to = check_window(check_date, settings.drift_check_window_days)
    snapshot = {**asdict(policy), "window_days": settings.drift_check_window_days}
    t0, t1 = window_bounds(settings, d_from, d_to)
    ids = [int(r[0]) for r in db.execute(text(_MODELS), {"t0": t0, "t1": t1}).all()]

    stored = skipped = failed = 0
    retryable: list[str] = []
    for mid in ids:
        mv = db.get(ModelVersion, mid)
        if mv is None:  # pragma: no cover - the id came from the same transaction
            continue
        try:
            with db.begin_nested():
                row = assess_one(db, settings, mv, d_from, d_to, now)
        except Exception as exc:  # noqa: BLE001 - one model's failure must not hide the others
            log.exception("drift check failed for model %s", mid)
            row = failed_row(exc)
            failed += 1
            if is_retryable(exc):
                retryable.append(f"model {mid}: {row['error']}")
        if _store(db, mv, job.id, check_date, d_from, d_to, row, snapshot):
            stored += 1
        else:
            skipped += 1  # already assessed for this check_date: left untouched
    db.commit()
    if retryable:  # results of the other models are already committed; a retry only fills the gaps
        raise RuntimeError(
            f"{len(retryable)} drift check(s) failed: " + " | ".join(retryable)[:500]
        )
    return {
        "check_date": check_date.isoformat(),
        "window": [d_from.isoformat(), d_to.isoformat()],
        "models": len(ids),
        "stored": stored,
        "already_assessed": skipped,
        "failed": failed,
    }
