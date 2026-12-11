"""Pipeline health alert rules (PURE)."""

from datetime import datetime, timedelta
from typing import Any


def evaluate_health(
    *,
    now: datetime,
    active_models: int,
    last_forecast_success: datetime | None,
    last_train_success: datetime | None,
    workers_last_seen: list[datetime],
    queued_jobs: int,
    oldest_queued: datetime | None,
    failed_last_24h: int,
    stale_after_minutes: int,
    worker_dead_after_seconds: int,
    backlog_after_minutes: int = 15,
    anomaly_scans_seen: bool = False,
    last_anomaly_scan_success: datetime | None = None,
    anomaly_stale_after_minutes: int = 0,
    drift_state: str | None = None,
    drift_models_with_warnings: int = 0,
) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []

    def add(code: str, severity: str, message: str) -> None:
        alerts.append({"code": code, "severity": severity, "message": message})

    if active_models == 0:
        add("NO_ACTIVE_MODEL", "info", "No model is ACTIVE; no scheduled forecasts are produced.")
    elif last_forecast_success is None or now - last_forecast_success > timedelta(
        minutes=stale_after_minutes
    ):
        add(
            "STALE_FORECASTS",
            "critical",
            f"No successful forecast job in the last {stale_after_minutes} minutes while {active_models} model(s) are ACTIVE.",
        )
    alive = [
        w for w in workers_last_seen if now - w <= timedelta(seconds=worker_dead_after_seconds)
    ]
    if (queued_jobs > 0 or active_models > 0) and not alive:
        add(
            "NO_WORKER_ALIVE",
            "critical",
            "No worker has reported in recently; queued and scheduled work is not running.",
        )
    if oldest_queued is not None and now - oldest_queued > timedelta(minutes=backlog_after_minutes):
        add(
            "QUEUE_BACKLOG",
            "warning",
            f"Oldest queued job has waited more than {backlog_after_minutes} minutes.",
        )
    # Data-flag scans are advisory, so a stall is a warning, not critical. It only applies once scans have been
    # scheduled at least once (anomaly_scans_seen): a system that never ran one is not "stale".
    if (
        anomaly_scans_seen
        and anomaly_stale_after_minutes > 0
        and (
            last_anomaly_scan_success is None
            or now - last_anomaly_scan_success > timedelta(minutes=anomaly_stale_after_minutes)
        )
    ):
        add(
            "STALE_ANOMALY_SCANS",
            "warning",
            f"No successful data-flag scan in the last {anomaly_stale_after_minutes} minutes; new flags are not being produced.",
        )
    # Drift checks are advisory: a stalled or failed check is a warning (it means "unmonitored", not "drifting"), findings are only info,
    # and a system that never ran one is not "stale". A drift finding never makes the pipeline unhealthy.
    if drift_state == "STALE":
        add(
            "STALE_DRIFT_CHECKS",
            "warning",
            "No recent successful scheduled drift check; model drift is not being monitored right now.",
        )
    elif drift_state == "FAILED":
        add(
            "DRIFT_CHECK_FAILED",
            "warning",
            "The latest scheduled drift check failed; model drift is not being monitored right now.",
        )
    if drift_models_with_warnings > 0:
        add(
            "DRIFT_ADVISORY",
            "info",
            f"{drift_models_with_warnings} model(s) show advisory drift warnings in the latest scheduled check (see Model drift monitoring below).",
        )
    if failed_last_24h > 0:
        add("FAILED_JOBS", "warning", f"{failed_last_24h} job(s) failed in the last 24 hours.")
    return alerts
