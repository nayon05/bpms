"""Static wiring checks for the ANOMALY_SCAN job (no database): the places that must agree do agree."""

import ast
import re
from datetime import UTC, datetime
from pathlib import Path

from app.jobs.schedule import anomaly_job_key, forecast_job_key
from app.jobs.states import MAX_ATTEMPTS, JobType

ROOT = Path(__file__).resolve().parents[2]
MIGRATION = (
    ROOT / "migrations/versions/0013_anomaly_scan_job_type.py"
).read_text()  # introduced ANOMALY_SCAN
MAINT = (
    ROOT / "migrations/versions/0014_maintenance_job_type.py"
).read_text()  # introduced MAINTENANCE
LATEST = (
    ROOT / "migrations/versions/0017_model_drift_checks.py"
).read_text()  # introduced DRIFT_CHECK (the newest job-type constraint)
TASKS = (ROOT / "app/ml/tasks.py").read_text()
WORKER = (ROOT / "workers/main.py").read_text()


def _constraint_values(sql: str, after: str) -> set[str]:
    block = sql[sql.index(after) :]
    m = re.search(r"job_type IN \(([^)]*)\)", block)
    assert m
    return set(re.findall(r"'([^']+)'", m.group(1)))


def test_migration_13_allowed_the_three_types_it_introduced():
    assert _constraint_values(MIGRATION, "def upgrade") == {"TRAIN", "FORECAST", "ANOMALY_SCAN"}


def test_migration_14_allowed_the_four_types_it_knew():
    assert _constraint_values(MAINT, "def upgrade") == {
        "TRAIN",
        "FORECAST",
        "ANOMALY_SCAN",
        "MAINTENANCE",
    }


def test_the_latest_job_type_migration_allows_exactly_the_job_types_in_the_enum():
    assert _constraint_values(LATEST, "def upgrade") == {t.value for t in JobType}


def test_downgrade_restores_the_previous_two_types_after_removing_rows_it_would_reject():
    down = MIGRATION[MIGRATION.index("def downgrade") :]
    assert _constraint_values(MIGRATION, "def downgrade") == {"TRAIN", "FORECAST"}
    assert down.index("DELETE FROM background_jobs") < down.index("ADD CONSTRAINT")


def test_migration_chain_and_no_percent_characters_in_the_code():
    assert 'revision = "0013"' in MIGRATION and 'down_revision = "0012"' in MIGRATION
    assert "%" not in MIGRATION.split("branch_labels", 1)[1]


def test_every_job_type_has_a_worker_handler():
    tree = ast.parse(TASKS)
    handlers = next(
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "HANDLERS" for t in n.targets)
    )
    keys = {k.value for k in handlers.value.keys}  # type: ignore[attr-defined]
    assert keys == {t.value for t in JobType}


def test_the_worker_schedules_anomaly_scans_only_when_it_serves_that_type():
    assert "JobType.ANOMALY_SCAN in types" in WORKER and "schedule_anomaly_scans" in WORKER
    assert "settings.anomaly_scan_interval_minutes" in WORKER


def test_idempotency_keys_are_per_hour_and_do_not_collide_with_forecast_keys():
    t = datetime(2026, 11, 4, 9, 30, tzinfo=UTC)
    same_hour = datetime(2026, 11, 4, 9, 59, tzinfo=UTC)
    next_hour = datetime(2026, 11, 4, 10, 0, tzinfo=UTC)
    assert anomaly_job_key(t) == anomaly_job_key(same_hour) != anomaly_job_key(next_hour)
    assert anomaly_job_key(t).startswith("anomaly_scan:")
    assert anomaly_job_key(t) != forecast_job_key(1, t)


def test_every_job_type_has_an_attempt_budget():
    """queue.enqueue indexes MAX_ATTEMPTS by job type: a new type without an entry crashes the first enqueue
    (found by the real-database run, not by the earlier wiring checks)."""
    assert set(MAX_ATTEMPTS) == set(JobType)
    assert all(isinstance(n, int) and n >= 1 for n in MAX_ATTEMPTS.values())
