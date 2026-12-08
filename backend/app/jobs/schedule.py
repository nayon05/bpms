from datetime import UTC, datetime, timedelta


def hour_bucket(now: datetime) -> str:
    """Idempotency bucket: at most one forecast job per model per UTC hour."""
    return now.astimezone(UTC).strftime("%Y%m%dT%H")


def forecast_job_key(model_version_id: int, now: datetime) -> str:
    return f"forecast:{model_version_id}:{hour_bucket(now)}"


def anomaly_job_key(now: datetime) -> str:
    """At most one anomaly scan job per UTC hour (the scheduler also spaces them by a configured interval)."""
    return f"anomaly_scan:{hour_bucket(now)}"


def maintenance_job_key(now: datetime) -> str:
    """At most one maintenance job per UTC day."""
    return f"maintenance:{now.astimezone(UTC).strftime('%Y%m%d')}"


def drift_check_date(now: datetime) -> str:
    """The UTC day a scheduled drift check belongs to. It travels in the job payload so a retry after midnight keeps the same key."""
    return now.astimezone(UTC).strftime("%Y-%m-%d")


def drift_check_job_key(now: datetime) -> str:
    """At most one drift-check job per UTC day."""
    return f"drift_check:{now.astimezone(UTC).strftime('%Y%m%d')}"


def is_due(last_run: datetime | None, now: datetime, interval_minutes: int) -> bool:
    return last_run is None or now - last_run >= timedelta(minutes=interval_minutes)
