"""Scheduled drift check (Step 2 of backlog C7): pure rules executed here, plus static wiring checks (no database, no FastAPI).

What these cannot prove is in docs/ml-pipeline.md: the SQL, the trigger and the worker loop are verified only by
tests/integration/test_drift_check.py against a real PostgreSQL.
"""

import ast
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.jobs.schedule import (
    anomaly_job_key,
    drift_check_date,
    drift_check_job_key,
    forecast_job_key,
    maintenance_job_key,
)
from app.jobs.states import (
    MAX_ATTEMPTS,
    JobType,
    NonRetryableError,
    decide_after_failure,
    decide_after_lease_expiry,
)
from app.ml import drift
from app.ml.drift_check import (
    ASSESSED,
    CHECK_FAILED,
    DRIFT_DETECTED,
    INSUFFICIENT_LIVE_DATA,
    MAX_ERROR_CHARS,
    MAX_STATUS_MODELS,
    MON_FAILED,
    MON_NEVER_RUN,
    MON_OK,
    MON_STALE,
    NO_DRIFT,
    NO_SCORED_FORECASTS,
    NO_TRAINING_BASELINE,
    NO_TRAINING_RANGE,
    RESULT_STATUSES,
    check_window,
    classify,
    clean_findings,
    failed_row,
    monitoring_state,
    no_forecast_findings,
    row_for,
    sanitize_error,
    summarize,
)
from app.ml.health import evaluate_health
from tests.unit.source_text import squash

ROOT = Path(__file__).resolve().parents[2]
JOB = (ROOT / "app/features/forecasting/drift_job.py").read_text()
MIG = (ROOT / "migrations/versions/0017_model_drift_checks.py").read_text()
WORKER = (ROOT / "workers/main.py").read_text()
TASKS = (ROOT / "app/ml/tasks.py").read_text()
NOW = datetime(2026, 11, 25, 3, 0, tzinfo=UTC)


def w(code, sev="warning"):  # type: ignore[no-untyped-def]
    return {
        "code": code,
        "severity": sev,
        "model_version_id": 7,
        "message": "m",
        "observed": 1.0,
        "expected": 0.5,
        "n": 200,
    }


def group(n=500, **kw):  # type: ignore[no-untyped-def]
    g = {
        "model_version_id": 7,
        "horizon_hours": None,
        "n_forecasts": n,
        "n_matched": n,
        "wape": 0.045,
        "bias_pct": -0.4,
        "n_interval": 0,
        "interval_coverage": None,
    }
    g.update(kw)
    return g


def evaluation(folds=(0.040, 0.035, 0.050, 0.045)):  # type: ignore[no-untyped-def]
    return {
        "per_fold": [{"candidate_wape": f} for f in folds],
        "candidate": {"bias_pct": -0.4},
        "intervals": {"nominal": 0.8},
    }


# ------------------------------------------------------------------------------------------------ classification


def test_a_warning_is_drift_detected_even_when_notes_accompany_it():
    assert classify([w("BIAS_SHIFT"), w("NO_TRAINING_RANGE", "info")], 500) == DRIFT_DETECTED


def test_an_assessed_model_with_no_findings_is_no_drift():
    assert classify([], 500) == NO_DRIFT


@pytest.mark.parametrize(
    "code,n,expected",
    [
        ("NO_TRAINING_BASELINE", 0, NO_TRAINING_BASELINE),
        ("NO_TRAINING_BASELINE", 900, NO_TRAINING_BASELINE),
        ("INSUFFICIENT_LIVE_DATA", 40, INSUFFICIENT_LIVE_DATA),
        ("INSUFFICIENT_LIVE_DATA", 0, NO_SCORED_FORECASTS),
        ("NO_TRAINING_RANGE", 500, NO_TRAINING_RANGE),
    ],
)
def test_every_way_of_being_unassessed_has_its_own_status_and_none_is_no_drift(code, n, expected):  # type: ignore[no-untyped-def]
    got = classify([w(code, "info")], n)
    assert got == expected and got not in ASSESSED and got != NO_DRIFT


def test_the_statuses_match_the_database_constraint_exactly():
    in_sql = set(
        re.findall(r"'([A-Z_]+)'", MIG[MIG.index("ck_drift_status") : MIG.index("ck_drift_window")])
    )
    assert in_sql == set(RESULT_STATUSES)


def test_real_detector_output_is_classified_consistently():
    P = drift.DriftPolicy()
    assert classify(drift.assess_model(7, evaluation(), group(), P), 500) == NO_DRIFT
    assert classify(drift.assess_model(7, evaluation(), group(wape=0.2), P), 500) == DRIFT_DETECTED
    assert classify(drift.assess_model(7, None, group(), P), 500) == NO_TRAINING_BASELINE
    assert (
        classify(drift.assess_model(7, evaluation(), group(n=50), P), 50) == INSUFFICIENT_LIVE_DATA
    )
    assert (
        classify(drift.assess_model(7, evaluation(folds=(0.04, 0.05)), group(), P), 500)
        == NO_TRAINING_RANGE
    )
    assert classify(drift.assess_model(7, evaluation(), None, P), 0) == NO_SCORED_FORECASTS


def test_a_model_with_nothing_to_score_is_never_recorded_as_healthy():
    for ev, expected in (
        (evaluation(), NO_SCORED_FORECASTS),
        (None, NO_TRAINING_BASELINE),
        ({}, NO_TRAINING_BASELINE),
    ):
        r = row_for(7, no_forecast_findings(7, ev, 168), None)
        assert r["result_status"] == expected and r["n_matched"] == 0 and r["findings"]


# ------------------------------------------------------------------------------------------------------ rows


def test_row_for_stores_counts_metrics_and_findings_and_row_for_failure_stores_a_bounded_sanitized_error():
    r = row_for(7, [w("BIAS_SHIFT")], group(n=300, n_interval=120))
    assert (r["n_matched"], r["n_forecasts"], r["n_interval"]) == (300, 300, 120) and r[
        "live_metrics"
    ]["wape"] == 0.045
    f = failed_row(RuntimeError("boom\n  at /srv/app/secret/path.py line 3\n" + "x" * 1000))
    assert (
        f["result_status"] == CHECK_FAILED
        and "\n" not in f["error"]
        and len(f["error"]) <= MAX_ERROR_CHARS
    )
    assert (
        f["error"].startswith("RuntimeError: boom") and f["findings"] == [] and f["n_matched"] == 0
    )


def test_sanitize_error_never_includes_a_traceback():
    try:
        raise ValueError("bad")
    except ValueError as exc:
        assert "Traceback" not in sanitize_error(exc) and sanitize_error(exc) == "ValueError: bad"


def test_the_window_is_inclusive_fixed_by_the_check_date_and_validated():
    assert check_window(date(2026, 11, 25), 14) == (date(2026, 11, 12), date(2026, 11, 25))
    assert check_window(date(2026, 11, 25), 7) == (date(2026, 11, 19), date(2026, 11, 25))
    assert check_window(date(2026, 11, 25), 1) == (date(2026, 11, 25), date(2026, 11, 25))
    with pytest.raises(ValueError):
        check_window(date(2026, 11, 25), 0)


def test_stored_findings_are_cleaned_never_trusted():
    raw = [
        w("BIAS_SHIFT"),
        "junk",
        5,
        None,
        {"no_code": 1},
        {"code": 7},
        {"code": "X", "severity": {"a": 1}, "message": "y" * 900},
        {"code": "Y", "severity": "alarm", "message": None},
    ]
    got = clean_findings(raw)
    assert [f["code"] for f in got] == ["BIAS_SHIFT", "X", "Y"]
    assert (
        got[1]["severity"] == "info" and len(got[1]["message"]) == 400 and got[2]["message"] == ""
    )
    assert (
        got[2]["severity"] == "alarm"
    )  # passed through: the UI treats anything but "warning" as quiet
    assert (
        clean_findings(None) == [] and clean_findings({"a": 1}) == [] and clean_findings("x") == []
    )


# ------------------------------------------------------------------------------------------- monitoring state


def state(**kw):  # type: ignore[no-untyped-def]
    base = dict(
        jobs_seen=True,
        last_success_at=NOW - timedelta(hours=3),
        last_job_status="SUCCEEDED",
        last_job_finished_at=NOW - timedelta(hours=3),
        now=NOW,
        stale_after_hours=48,
    )
    base.update(kw)
    return monitoring_state(**base)


def test_the_check_is_never_run_ok_stale_or_failed_independent_of_findings():
    assert (
        state(
            jobs_seen=False, last_success_at=None, last_job_status=None, last_job_finished_at=None
        )
        == MON_NEVER_RUN
    )
    assert state() == MON_OK
    assert (
        state(
            last_success_at=NOW - timedelta(hours=49),
            last_job_finished_at=NOW - timedelta(hours=49),
        )
        == MON_STALE
    )
    assert (
        state(last_success_at=NOW - timedelta(hours=48)) == MON_OK
    )  # exactly at the limit is not beyond it
    assert (
        state(last_job_status="FAILED", last_job_finished_at=NOW - timedelta(hours=1)) == MON_FAILED
    )
    assert (
        state(
            jobs_seen=True,
            last_success_at=None,
            last_job_status="QUEUED",
            last_job_finished_at=None,
        )
        == MON_STALE
    )  # queued, never succeeded


def test_a_failure_older_than_the_last_success_does_not_mask_a_working_check():
    assert state(last_job_status="FAILED", last_job_finished_at=NOW - timedelta(hours=10)) == MON_OK
    assert (
        state(last_success_at=None, last_job_status="FAILED", last_job_finished_at=NOW)
        == MON_FAILED
    )


def test_summary_counts_every_status_shows_warnings_first_and_is_bounded():
    rows = [{"model_version_id": i, "result_status": NO_DRIFT} for i in range(1, 80)]
    rows += [
        {"model_version_id": 500, "result_status": DRIFT_DETECTED},
        {"model_version_id": 501, "result_status": CHECK_FAILED},
        {"model_version_id": 502, "result_status": "SOMETHING_NEW"},
    ]
    s = summarize(rows)
    assert (
        s["models_checked"] == 82
        and s["counts"][DRIFT_DETECTED] == 1
        and s["counts"][NO_DRIFT] == 79
    )
    assert s["models_with_warnings"] == 1 and set(s["counts"]) == set(
        RESULT_STATUSES
    )  # an unknown status is not counted as anything
    assert [m["model_version_id"] for m in s["models"][:2]] == [500, 501] and len(
        s["models"]
    ) == MAX_STATUS_MODELS
    assert summarize([])["models_checked"] == 0 and summarize([])["models"] == []


# ------------------------------------------------------------------------------------- health alerts (advisory)


def health(**kw):  # type: ignore[no-untyped-def]
    base = dict(
        now=NOW,
        active_models=1,
        last_forecast_success=NOW,
        last_train_success=None,
        workers_last_seen=[NOW],
        queued_jobs=0,
        oldest_queued=None,
        failed_last_24h=0,
        stale_after_minutes=180,
        worker_dead_after_seconds=300,
    )
    base.update(kw)
    return evaluate_health(**base)


def test_drift_alerts_are_warnings_when_unmonitored_and_only_info_when_drifting():
    assert (
        health() == []
        and health(drift_state=MON_OK) == []
        and health(drift_state=MON_NEVER_RUN) == []
    )
    assert [a["code"] for a in health(drift_state=MON_STALE)] == ["STALE_DRIFT_CHECKS"]
    assert [a["code"] for a in health(drift_state=MON_FAILED)] == ["DRIFT_CHECK_FAILED"]
    advisory = health(drift_state=MON_OK, drift_models_with_warnings=2)
    assert [(a["code"], a["severity"]) for a in advisory] == [
        ("DRIFT_ADVISORY", "info")
    ]  # drift never makes the pipeline unhealthy


# ---------------------------------------------------------------------------------- job registration (wiring)


def test_the_job_type_is_registered_everywhere_it_must_be():
    assert JobType.DRIFT_CHECK.value == "DRIFT_CHECK"
    assert set(MAX_ATTEMPTS) == set(JobType) and MAX_ATTEMPTS[JobType.DRIFT_CHECK] == 3
    handlers = next(
        n
        for n in ast.walk(ast.parse(TASKS))
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "HANDLERS" for t in n.targets)
    )
    assert {k.value for k in handlers.value.keys} == {t.value for t in JobType}  # type: ignore[attr-defined]
    assert '"DRIFT_CHECK": run_drift_check_job' in TASKS
    assert "choices=[t.value for t in JobType]" in WORKER  # --types accepts it automatically
    up = MIG[MIG.index("def upgrade") : MIG.index("def downgrade")]
    assert "'DRIFT_CHECK'" in up and "ADD CONSTRAINT ck_job_type" in up


def test_the_migration_is_chained_reviewed_and_safe():
    assert 'revision = "0017"' in MIG and 'down_revision = "0016"' in MIG
    assert "%" not in MIG.split("branch_labels", 1)[1]  # exec_driver_sql sends statements verbatim
    assert (
        "UNIQUE (model_version_id, check_date)" in MIG
    )  # the idempotency key lives in the database
    down = MIG[MIG.index("def downgrade") :]
    assert (
        down.index("SELECT count(*) FROM model_drift_checks")
        < down.index("DROP TABLE")
        < down.index("DELETE FROM background_jobs")
    )
    assert (
        "    if n:\n        raise RuntimeError(" in down and "downgrade refused" in down
    )  # evidence is never dropped silently
    assert "'MAINTENANCE'))" in down  # restores the previous constraint
    guard = MIG[MIG.index("_GUARD") : MIG.index("def upgrade")]
    assert "cannot be deleted" in guard and "CHECK_FAILED" in guard and "is final" in guard


def test_the_scheduler_is_idempotent_per_utc_day_and_does_not_collide_with_other_keys():
    a, b, nxt = NOW, NOW.replace(hour=23, minute=59), NOW + timedelta(days=1)
    assert drift_check_job_key(a) == drift_check_job_key(b) != drift_check_job_key(nxt)
    local = datetime(2026, 11, 25, 22, 0, tzinfo=UTC).astimezone(
        ZoneInfo("Asia/Dhaka")
    )  # 04:00 on the 26th in Dhaka, still the 25th UTC
    assert drift_check_date(local) == "2026-11-25" and drift_check_job_key(
        local
    ) == drift_check_job_key(a)  # identity is UTC, not local
    assert (
        drift_check_date(NOW) == "2026-11-25" and drift_check_job_key(NOW) == "drift_check:20261125"
    )
    keys = {
        drift_check_job_key(NOW),
        anomaly_job_key(NOW),
        maintenance_job_key(NOW),
        forecast_job_key(1, NOW),
    }
    assert len(keys) == 4
    sched = (ROOT / "app/jobs/scheduler.py").read_text()
    assert (
        '{"check_date": drift_check_date(now)}' in sched
        and "idempotency_key=drift_check_job_key(now)" in sched
    )


def test_the_worker_schedules_drift_checks_only_when_it_serves_that_type_and_at_the_configured_spacing():
    worker = squash(WORKER)
    assert squash("JobType.DRIFT_CHECK in types") in worker and "schedule_drift_checks" in worker
    assert squash("settings.drift_check_interval_hours * 60") in worker
    assert squash("scheduling_drift and is_due(last_drift_schedule") in worker
    cfg = squash((ROOT / "app/config.py").read_text())
    assert squash("drift_check_interval_hours: int = Field(default=24, ge=24, le=168)") in cfg
    assert squash("drift_check_window_days: int = Field(default=14, ge=7, le=90)") in cfg


def test_retry_and_lease_policy_for_the_new_type():
    assert decide_after_failure(JobType.DRIFT_CHECK, 1, 3, RuntimeError("transient")) == (
        "RETRY",
        30,
    )
    assert decide_after_failure(JobType.DRIFT_CHECK, 3, 3, RuntimeError("transient"))[0] == "FAIL"
    assert (
        decide_after_failure(JobType.DRIFT_CHECK, 1, 3, NonRetryableError("bad payload"))[0]
        == "FAIL"
    )
    assert (
        decide_after_lease_expiry(1, 3) == "REQUEUE" and decide_after_lease_expiry(3, 3) == "FAIL"
    )


# ------------------------------------------------------------------------------ the handler (static, advisory)


def test_the_handler_reuses_the_detector_and_the_shared_scoring_and_adds_no_algorithm():
    assert (
        "drift.assess_groups(groups, {mv.id: mv.evaluation}, policy)" in JOB
        and "score_subject_window(" in JOB
    )
    assert "drift_policy(settings)" in JOB
    for forbidden in ("wape", "bias_pct", "coverage"):
        assert forbidden not in JOB.replace("live_metrics", ""), (
            forbidden
        )  # no metric is computed here
    # the accuracy API and the drift check share ONE metric function (app.ml.accuracy.score_forecasts)
    svc = (ROOT / "app/features/forecasting/forecast_service.py").read_text()
    scoring = (ROOT / "app/features/forecasting/scoring.py").read_text()
    assert "accuracy.score_forecasts(" in svc[svc.index("def _accuracy(") :]
    assert "accuracy.score_forecasts(" in scoring[scoring.index("def score_subject_window(") :]


def test_the_handler_is_advisory_it_only_inserts_drift_rows():
    sql_stmts = re.findall(r'"""(.*?)"""', JOB, flags=re.S)
    writes = [
        s
        for stmt in sql_stmts
        for s in re.findall(r"\b(INSERT INTO|UPDATE|DELETE FROM)\s+([a-z_]+)", stmt)
    ]
    assert writes and {t for _, t in writes} <= {"model_drift_checks"}, writes
    for forbidden in (
        "ml_model_versions SET",
        "SET status",
        "promote",
        "rollback",
        "request_training",
        "enqueue(",
        "TrainingRun",
        "power_forecasts SET",
        "UPDATE hourly",
        "registry_service",
    ):
        assert forbidden not in JOB, forbidden
    assert not re.search(
        r"^\s*\w+\.status\s*=[^=]", JOB, flags=re.M
    )  # no Python assignment to a status
    assert "db.add(" not in JOB and "db.delete(" not in JOB


def test_idempotency_and_failure_handling_in_the_handler():
    assert "ON CONFLICT (model_version_id, check_date) DO UPDATE" in JOB
    assert (
        "WHERE model_drift_checks.result_status = 'CHECK_FAILED'" in JOB
    )  # only a failure placeholder is replaceable
    assert (
        'job.payload or {}).get("check_date")' in JOB and "invalid check_date" in JOB
    )  # the key comes from the payload, not the clock
    assert (
        "with db.begin_nested():" in JOB and "failed_row(exc)" in JOB
    )  # one bad model neither poisons the transaction nor hides the rest
    assert JOB.index("db.commit()") < JOB.index(
        "raise RuntimeError"
    )  # results are saved BEFORE a retryable failure is raised
    assert "is_retryable(exc)" in JOB and "invalid drift policy" in JOB


def test_every_model_with_forecasts_in_the_window_and_every_active_model_is_in_scope():
    assert "mv.status = 'ACTIVE'" in JOB and "EXISTS (SELECT 1 FROM power_forecasts" in JOB
    assert (
        "\n   OR EXISTS (SELECT 1 FROM power_forecasts" in JOB and "AND EXISTS" not in JOB
    )  # a non-ACTIVE model with scored history is still monitored


def test_a_drift_check_never_changes_anything_the_other_jobs_own():
    for path in (ROOT / "app/ml/drift_check.py", ROOT / "app/ml/drift.py"):
        src = path.read_text()
        for forbidden in (
            "sqlalchemy",
            "import app.features",
            "from app.features",
            "enqueue",
            "UPDATE",
        ):
            assert forbidden not in src, (path.name, forbidden)


def test_the_new_settings_and_files_are_documented():
    env = (ROOT.parent / ".env.example").read_text()
    deploy = (ROOT.parent / "docs/deployment.md").read_text()
    assert "DRIFT_CHECK_INTERVAL_HOURS=24" in env and "DRIFT_CHECK_WINDOW_DAYS=14" in env
    for name in ("DRIFT_CHECK_INTERVAL_HOURS", "DRIFT_CHECK_WINDOW_DAYS", "DRIFT_CHECK"):
        assert name in deploy, name
    ml = (ROOT.parent / "docs/ml-pipeline.md").read_text()
    assert "Scheduled drift checks" in ml and "model_drift_checks" in ml
