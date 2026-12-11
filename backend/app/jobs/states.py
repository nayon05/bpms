"""Job vocabulary and retry policy (PURE)."""

from enum import StrEnum

from app.core.exceptions import AppError
from app.ml.errors import (
    HolidayCoverageError,
    InsufficientHistoryError,
    InvalidSeriesError,
    ModelUnavailable,
)


class JobType(StrEnum):
    TRAIN = "TRAIN"
    FORECAST = "FORECAST"
    ANOMALY_SCAN = "ANOMALY_SCAN"
    MAINTENANCE = "MAINTENANCE"
    DRIFT_CHECK = "DRIFT_CHECK"


class JobStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


# Training is retried once only after a worker crash; forecasts are idempotent so they may retry more.
# Every JobType needs a budget: queue.enqueue indexes this table (test_every_job_type_has_an_attempt_budget).
# ANOMALY_SCAN is idempotent (unique flags), so a retry after a transient failure is safe.
# MAINTENANCE only deletes rows matching a retention predicate, so a repeat is a no-op.
# DRIFT_CHECK is keyed (model, check_date) in the database, so a repeat only fills gaps; it is advisory and never retrains anything.
MAX_ATTEMPTS = {
    JobType.TRAIN: 2,
    JobType.FORECAST: 3,
    JobType.ANOMALY_SCAN: 3,
    JobType.MAINTENANCE: 3,
    JobType.DRIFT_CHECK: 3,
}


class NonRetryableError(Exception):
    """A failure that retrying cannot fix (bad input, gate refusal, integrity failure)."""


class ArtifactIntegrityError(NonRetryableError):
    """Artifact missing, outside the artifact directory, or checksum mismatch."""


def backoff_seconds(attempt: int, base: int = 30, cap: int = 900) -> int:
    """Delay before attempt+1: base * 2^(attempt-1), capped."""
    return min(cap, base * (1 << max(attempt - 1, 0)))


def is_retryable(exc: BaseException) -> bool:
    return not isinstance(
        exc,
        (
            NonRetryableError,
            InsufficientHistoryError,
            InvalidSeriesError,
            ModelUnavailable,
            HolidayCoverageError,
            AppError,
        ),
    )


def decide_after_failure(
    job_type: JobType, attempts: int, max_attempts: int, exc: BaseException
) -> tuple[str, int | None]:
    """('RETRY', delay_seconds) or ('FAIL', None). `attempts` already counts the attempt that just failed."""
    if is_retryable(exc) and attempts < max_attempts:
        return "RETRY", backoff_seconds(attempts)
    return "FAIL", None


def decide_after_lease_expiry(attempts: int, max_attempts: int) -> str:
    """A RUNNING job whose worker stopped heartbeating: requeue if attempts remain, else fail."""
    return "REQUEUE" if attempts < max_attempts else "FAIL"
