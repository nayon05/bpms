"""Housekeeping retention policy (PURE: no database, no settings object, no clock of its own).

What may be purged, and what never may:

* refresh tokens: only rows that expired more than `refresh_token_days` ago. An expired token is already
  refused, so deleting it removes nothing a person or an attacker could still use. Live tokens, including
  revoked-but-unexpired ones (needed for reuse detection), are never touched.
* background jobs: only finished ones (SUCCEEDED older than `job_days`; FAILED/CANCELLED older than
  `failed_job_days`, which is never shorter) and never a job a training run points to (that row is evidence).
* worker rows: workers not seen for `worker_days`.
* orphaned model files: reported only unless `orphan_artifact_days` > 0 (then at least MIN_ORPHAN_DAYS; see
  app.ml.artifact_cleanup for the rules that keep every model that is, or could be, in use).
* forecasts: only when `forecast_days` > 0 (0 = keep forever, the default). They are the evidence behind the
  accuracy history, so removal is an explicit, documented choice with a floor of MIN_FORECAST_RETENTION_DAYS.

Never purged here: the audit log, entry revisions, model versions, training runs, anomaly flags.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

MIN_FORECAST_RETENTION_DAYS = 30
MIN_ORPHAN_ARTIFACT_DAYS = (
    7  # must equal app.ml.artifact_cleanup.MIN_ORPHAN_DAYS (pinned by a test)
)


@dataclass(frozen=True)
class RetentionPolicy:
    refresh_token_days: int
    job_days: int
    failed_job_days: int
    worker_days: int
    forecast_days: int  # 0 = keep forever
    orphan_artifact_days: int = 0  # 0 = report orphaned model files, never delete them

    def problems(self) -> list[str]:
        out: list[str] = []
        for name in ("refresh_token_days", "job_days", "failed_job_days", "worker_days"):
            if getattr(self, name) < 1:
                out.append(f"{name} must be at least 1")
        if self.failed_job_days < self.job_days:
            out.append(
                "failed_job_days must not be shorter than job_days (failures are kept at least as long)"
            )
        if self.forecast_days != 0 and self.forecast_days < MIN_FORECAST_RETENTION_DAYS:
            out.append(
                f"forecast_days must be 0 (keep everything) or at least {MIN_FORECAST_RETENTION_DAYS}"
            )
        if self.orphan_artifact_days != 0 and self.orphan_artifact_days < MIN_ORPHAN_ARTIFACT_DAYS:
            out.append(
                f"orphan_artifact_days must be 0 (report only) or at least {MIN_ORPHAN_ARTIFACT_DAYS}"
            )
        return out


@dataclass(frozen=True)
class Cutoffs:
    refresh_tokens_expired_before: datetime
    jobs_succeeded_before: datetime
    jobs_failed_before: datetime
    workers_seen_before: datetime
    forecasts_target_before: datetime | None  # None = forecasts are not purged


def compute_cutoffs(policy: RetentionPolicy, now: datetime) -> Cutoffs:
    """Raises ValueError for an invalid policy or a naive timestamp."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    problems = policy.problems()
    if problems:
        raise ValueError("; ".join(problems))
    return Cutoffs(
        refresh_tokens_expired_before=now - timedelta(days=policy.refresh_token_days),
        jobs_succeeded_before=now - timedelta(days=policy.job_days),
        jobs_failed_before=now - timedelta(days=policy.failed_job_days),
        workers_seen_before=now - timedelta(days=policy.worker_days),
        forecasts_target_before=(now - timedelta(days=policy.forecast_days))
        if policy.forecast_days
        else None,
    )
