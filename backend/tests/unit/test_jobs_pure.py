from datetime import UTC, datetime, timedelta

from app.core.exceptions import Conflict
from app.jobs.schedule import forecast_job_key, hour_bucket, is_due
from app.jobs.states import (
    MAX_ATTEMPTS,
    ArtifactIntegrityError,
    JobType,
    NonRetryableError,
    backoff_seconds,
    decide_after_failure,
    decide_after_lease_expiry,
    is_retryable,
)
from app.ml.errors import InsufficientHistoryError, InvalidSeriesError, ModelUnavailable


def test_backoff_is_exponential_and_capped() -> None:
    assert [backoff_seconds(a) for a in (1, 2, 3, 4)] == [30, 60, 120, 240]
    assert backoff_seconds(20) == 900 and backoff_seconds(0) == 30


def test_retry_classification() -> None:
    for exc in (
        NonRetryableError("x"),
        ArtifactIntegrityError("x"),
        InsufficientHistoryError("x"),
        InvalidSeriesError("x"),
        ModelUnavailable("x"),
        Conflict("gate refused"),
    ):
        assert not is_retryable(exc), exc
    for exc in (RuntimeError("db blip"), ConnectionError("lost"), TimeoutError()):
        assert is_retryable(exc), exc


def test_failure_decisions_respect_attempt_budget() -> None:
    assert decide_after_failure(JobType.FORECAST, 1, 3, RuntimeError()) == ("RETRY", 30)
    assert decide_after_failure(JobType.FORECAST, 2, 3, RuntimeError()) == ("RETRY", 60)
    assert decide_after_failure(JobType.FORECAST, 3, 3, RuntimeError()) == (
        "FAIL",
        None,
    )  # budget exhausted
    assert decide_after_failure(JobType.TRAIN, 1, 2, InsufficientHistoryError("x")) == (
        "FAIL",
        None,
    )  # never retried
    assert MAX_ATTEMPTS[JobType.TRAIN] == 2 and MAX_ATTEMPTS[JobType.FORECAST] == 3


def test_lease_expiry_decision() -> None:
    assert (
        decide_after_lease_expiry(1, 2) == "REQUEUE" and decide_after_lease_expiry(2, 2) == "FAIL"
    )


def test_idempotency_buckets() -> None:
    t = datetime(2026, 3, 1, 10, 59, 59, tzinfo=UTC)
    assert (
        hour_bucket(t) == "20260301T10" and hour_bucket(t + timedelta(seconds=1)) == "20260301T11"
    )
    assert (
        forecast_job_key(7, t)
        == "forecast:7:20260301T10"
        == forecast_job_key(7, t - timedelta(minutes=30))
    )
    assert forecast_job_key(7, t) != forecast_job_key(8, t)
    dhaka = t.astimezone(
        __import__("zoneinfo").ZoneInfo("Asia/Dhaka")
    )  # same instant, different tz
    assert hour_bucket(dhaka) == hour_bucket(t)


def test_schedule_due() -> None:
    now = datetime(2026, 3, 1, 10, 0, tzinfo=UTC)
    assert (
        is_due(None, now, 60)
        and not is_due(now - timedelta(minutes=59), now, 60)
        and is_due(now - timedelta(minutes=60), now, 60)
    )


def test_model_transition_pairs_match_migration_trigger() -> None:
    import re
    from pathlib import Path

    from app.ml.registry_states import ALLOWED_MODEL_TRANSITIONS

    sql = (
        Path(__file__).resolve().parents[2] / "migrations/versions/0011_jobs_registry_forecasts.py"
    ).read_text()
    block = sql[sql.index("NOT IN (") : sql.index("THEN", sql.index("NOT IN ("))]
    assert set(re.findall(r"\('([A-Z]+)', '([A-Z]+)'\)", block)) == set(ALLOWED_MODEL_TRANSITIONS)
    assert len(ALLOWED_MODEL_TRANSITIONS) == 4
    assert not any(
        a == "REJECTED" or b == "CANDIDATE" for a, b in ALLOWED_MODEL_TRANSITIONS
    )  # terminal / no way back


def test_new_constraint_messages_are_mapped() -> None:
    from app.core.db_errors import map_db_error
    from app.core.exceptions import Conflict

    class D:  # minimal duck-typed psycopg error
        sqlstate, diag = (
            "23505",
            type("Dg", (), {"constraint_name": "uq_one_open_run", "message_primary": ""})(),
        )

    class W(Exception):
        orig = D()

    err = map_db_error(W())
    assert isinstance(err, Conflict) and "already queued or running" in err.message
