from datetime import UTC, datetime, timedelta

from app.ml.health import evaluate_health

NOW = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
BASE = dict(
    now=NOW,
    active_models=0,
    last_forecast_success=None,
    last_train_success=None,
    workers_last_seen=[NOW - timedelta(seconds=10)],
    queued_jobs=0,
    oldest_queued=None,
    failed_last_24h=0,
    stale_after_minutes=180,
    worker_dead_after_seconds=60,
)


def codes(**over) -> set[str]:
    return {a["code"] for a in evaluate_health(**{**BASE, **over})}


def alert(**over) -> dict:
    return next(
        a for a in evaluate_health(**{**BASE, **over}) if a["code"] == "STALE_ANOMALY_SCANS"
    )


def test_a_system_that_never_scheduled_a_scan_is_not_stale():
    assert "STALE_ANOMALY_SCANS" not in codes()
    assert "STALE_ANOMALY_SCANS" not in codes(
        anomaly_stale_after_minutes=1080, anomaly_scans_seen=False
    )


def test_scans_that_were_scheduled_but_never_succeeded_raise_a_warning():
    a = alert(
        anomaly_scans_seen=True, anomaly_stale_after_minutes=1080, last_anomaly_scan_success=None
    )
    assert a["severity"] == "warning"  # advisory output, never critical
    assert "1080 minutes" in a["message"]


def test_a_recent_success_is_healthy_and_an_old_one_is_stale_with_the_boundary_exact():
    kw = dict(anomaly_scans_seen=True, anomaly_stale_after_minutes=1080)
    assert "STALE_ANOMALY_SCANS" not in codes(
        **kw, last_anomaly_scan_success=NOW - timedelta(minutes=30)
    )
    assert "STALE_ANOMALY_SCANS" not in codes(
        **kw, last_anomaly_scan_success=NOW - timedelta(minutes=1080)
    )
    assert "STALE_ANOMALY_SCANS" in codes(
        **kw, last_anomaly_scan_success=NOW - timedelta(minutes=1081)
    )


def test_a_zero_threshold_switches_the_rule_off():
    assert "STALE_ANOMALY_SCANS" not in codes(
        anomaly_scans_seen=True, anomaly_stale_after_minutes=0
    )


def test_the_existing_alerts_are_unaffected_and_independent():
    assert codes(active_models=2, last_forecast_success=NOW - timedelta(hours=5)) == {
        "STALE_FORECASTS"
    }
    both = codes(
        active_models=2,
        last_forecast_success=NOW - timedelta(hours=5),
        anomaly_scans_seen=True,
        anomaly_stale_after_minutes=60,
    )
    assert both == {"STALE_FORECASTS", "STALE_ANOMALY_SCANS"}
