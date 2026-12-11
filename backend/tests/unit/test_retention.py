"""Retention policy (pure) and the static wiring of the MAINTENANCE job (no database)."""

import ast
import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.jobs.retention import MIN_FORECAST_RETENTION_DAYS, RetentionPolicy, compute_cutoffs
from app.jobs.schedule import anomaly_job_key, maintenance_job_key
from app.jobs.states import MAX_ATTEMPTS, JobType

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 11, 7, 12, 0, tzinfo=UTC)


def policy(**kw) -> RetentionPolicy:  # type: ignore[no-untyped-def]
    base = dict(
        refresh_token_days=30,
        job_days=30,
        failed_job_days=90,
        worker_days=7,
        forecast_days=0,
        orphan_artifact_days=0,
    )
    base.update(kw)
    return RetentionPolicy(**base)  # type: ignore[arg-type]


def test_cutoffs_are_now_minus_the_configured_days():
    c = compute_cutoffs(policy(forecast_days=400), NOW)
    assert c.refresh_tokens_expired_before == NOW - timedelta(days=30)
    assert c.jobs_succeeded_before == NOW - timedelta(days=30)
    assert c.jobs_failed_before == NOW - timedelta(days=90)
    assert c.workers_seen_before == NOW - timedelta(days=7)
    assert c.forecasts_target_before == NOW - timedelta(days=400)


def test_forecast_purge_is_off_by_default_and_needs_an_explicit_value():
    assert compute_cutoffs(policy(), NOW).forecasts_target_before is None


def test_invalid_policies_are_rejected_with_a_reason():
    for bad, needle in [
        (policy(refresh_token_days=0), "refresh_token_days"),
        (policy(job_days=0), "job_days"),
        (policy(worker_days=-1), "worker_days"),
        (
            policy(job_days=60, failed_job_days=30),
            "failed_job_days",
        ),  # failures must be kept at least as long
        (policy(forecast_days=1), "forecast_days"),  # below the floor
        (policy(forecast_days=MIN_FORECAST_RETENTION_DAYS - 1), "forecast_days"),
    ]:
        with pytest.raises(ValueError, match=needle):
            compute_cutoffs(bad, NOW)


def test_the_floor_itself_is_allowed_and_equal_failed_and_job_days_are_allowed():
    assert policy(forecast_days=MIN_FORECAST_RETENTION_DAYS).problems() == []
    assert policy(job_days=30, failed_job_days=30).problems() == []


def test_a_naive_timestamp_is_refused():
    with pytest.raises(ValueError, match="timezone-aware"):
        compute_cutoffs(policy(), datetime(2026, 11, 7, 12, 0))


def test_cutoffs_do_not_depend_on_the_timezone_the_timestamp_is_expressed_in():
    dhaka = datetime(2026, 11, 7, 18, 0, tzinfo=timezone(timedelta(hours=6)))
    assert compute_cutoffs(policy(), dhaka) == compute_cutoffs(policy(), NOW)


def test_maintenance_key_is_per_utc_day_and_does_not_collide():
    a = datetime(2026, 11, 7, 0, 5, tzinfo=UTC)
    b = datetime(2026, 11, 7, 23, 55, tzinfo=UTC)
    c = datetime(2026, 11, 8, 0, 0, tzinfo=UTC)
    assert maintenance_job_key(a) == maintenance_job_key(b) != maintenance_job_key(c)
    assert maintenance_job_key(a).startswith("maintenance:") and maintenance_job_key(
        a
    ) != anomaly_job_key(a)


def test_maintenance_is_a_job_type_with_an_attempt_budget_and_a_handler():
    assert JobType.MAINTENANCE.value == "MAINTENANCE" and MAX_ATTEMPTS[JobType.MAINTENANCE] >= 1
    tree = ast.parse((ROOT / "app/ml/tasks.py").read_text())
    handlers = next(
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "HANDLERS" for t in n.targets)
    )
    assert "MAINTENANCE" in {k.value for k in handlers.value.keys}  # type: ignore[attr-defined]


def test_migration_14_chain_and_constraint():
    m = (ROOT / "migrations/versions/0014_maintenance_job_type.py").read_text()
    assert 'revision = "0014"' in m and 'down_revision = "0013"' in m
    assert "%" not in m.split("branch_labels", 1)[1]
    up = m[m.index("def upgrade") : m.index("def downgrade")]
    down = m[m.index("def downgrade") :]
    assert set(re.findall(r"'([A-Z_]+)'", up[up.index("job_type IN") :])) == {
        "TRAIN",
        "FORECAST",
        "ANOMALY_SCAN",
        "MAINTENANCE",
    }  # 0017 added DRIFT_CHECK
    assert down.index("DELETE FROM background_jobs") < down.index("ADD CONSTRAINT")


def test_the_worker_schedules_maintenance_only_when_it_serves_that_type():
    worker = (ROOT / "workers/main.py").read_text()
    assert "JobType.MAINTENANCE in types" in worker and "schedule_maintenance" in worker
    assert "settings.maintenance_interval_hours" in worker


def test_purge_never_touches_protected_tables_and_guards_training_jobs():
    src = (ROOT / "app/features/maintenance/purge.py").read_text()
    deleted_from = set(re.findall(r"DELETE FROM (\w+)", src))
    assert deleted_from == {"refresh_tokens", "background_jobs", "worker_status", "power_forecasts"}
    assert "NOT EXISTS (SELECT 1 FROM ml_training_runs r WHERE r.job_id = j.id)" in src
    assert "'QUEUED'" not in src and "'RUNNING'" not in src  # unfinished jobs are never purged
    for protected in (
        "audit_logs",
        "hourly_power_entry_revisions",
        "ml_model_versions",
        "anomaly_detections",
    ):
        # the job may READ ml_model_versions (to learn which model files are referenced) but never write to any of these
        assert not re.search(rf"(DELETE FROM|UPDATE|INSERT INTO|TRUNCATE)\s+{protected}", src), (
            protected
        )


def test_every_retention_setting_has_a_documented_env_name():
    cfg = (ROOT / "app/config.py").read_text()
    docs = (ROOT.parent / "docs/deployment.md").read_text()
    for name in re.findall(
        r"^\s+((?:retain_\w+|forecast_retention_days|orphan_artifact_days|maintenance_interval_hours)):",
        cfg,
        re.M,
    ):
        assert name.upper() in docs, name


def test_orphan_artifact_days_is_off_by_default_and_has_a_floor():
    assert policy().problems() == [] and policy(orphan_artifact_days=0).problems() == []
    assert policy(orphan_artifact_days=7).problems() == []
    for bad in (1, 6):
        with pytest.raises(ValueError, match="orphan_artifact_days"):
            compute_cutoffs(policy(orphan_artifact_days=bad), NOW)
