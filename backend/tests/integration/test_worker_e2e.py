"""End to end on a real PostgreSQL with SYNTHETIC entries: request -> worker trains -> candidate -> promote ->
scheduled forecast -> idempotent forecasts -> monitoring. Exercises the real queue, artifacts and SQL."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from app.core.context import RequestContext
from app.core.exceptions import Conflict
from app.features.forecasting import forecast_service
from app.features.forecasting import registry_service as reg
from app.features.forecasting.monitoring import pipeline_status
from app.features.users.repository import load_principal
from app.jobs import queue
from app.jobs.scheduler import schedule_forecasts
from app.jobs.states import JobType
from app.ml.acceptance import AcceptanceCriteria
from app.ml.artifacts import sha256_file
from app.ml.tasks import run_forecast_job
from tests.integration.conftest import Seed
from tests.integration.helpers import make_user
from tests.integration.ml_helpers import (
    approved_target,
    declare_holiday_coverage,
    settings_with_tmp_artifacts,
)
from tests.unit.synth import make_series
from workers.main import process_one

CTX = RequestContext()
OVERRIDES = {"max_folds": 2, "horizons": [1, 6, 24], "min_train_rows": 200}
LENIENT = AcceptanceCriteria(-1000.0, 1000.0, 1, 1, (1, 24))  # TEST ONLY values


def S(conn: Connection) -> Session:
    return Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)


def sf(conn: Connection):  # type: ignore[no-untyped-def]
    return lambda: S(conn)


def pbs_with_feeder(seed: Seed, code: str):  # type: ignore[no-untyped-def]
    p = seed.pbs(seed.zone("Z" + code), code)
    f = seed.feeder(seed.grid("G" + code), "F" + code)
    return p, f, seed.assignment(f, p, "2020-01-01")


def load_entries(conn: Connection, pbs: int, feeder: int, assignment: int, user: int, days: int):  # type: ignore[no-untyped-def]
    """`days` of hourly APPROVED entries ending at the last COMPLETED local hour (so forecast input is fresh)."""
    end = datetime.now(ZoneInfo("Asia/Dhaka")).replace(
        minute=0, second=0, microsecond=0
    ) - timedelta(hours=1)
    idx = pd.date_range(end=end, periods=days * 24, freq="h")
    values = make_series(days=days, seed=31).to_numpy()
    rows = [
        dict(a=assignment, f=feeder, p=pbs, d=ts.date(), h=ts.hour, u=user, v=round(float(v), 3))
        for ts, v in zip(idx, values, strict=True)
    ]
    conn.execute(
        text(
            "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, "
            "entered_by, received_from_grid_mw, status) VALUES (:a, :f, :p, :d, :h, :u, :v, 'APPROVED')"
        ),
        rows,
    )
    return idx


def superuser(conn: Connection, seed: Seed):  # type: ignore[no-untyped-def]
    uid = make_user(conn, seed, "su@example.test", "SUPER_ADMIN")
    with S(conn) as db:
        return uid, load_principal(db, uid)


def val(conn: Connection, sql: str, **p):  # type: ignore[no-untyped-def]
    return conn.execute(text(sql), p).one()


def test_request_train_promote_schedule_forecast_monitor(seed: Seed, conn: Connection) -> None:
    settings = settings_with_tmp_artifacts()
    uid, su = superuser(conn, seed)
    pbs, feeder, assignment = pbs_with_feeder(seed, "A")
    idx = load_entries(conn, pbs, feeder, assignment, uid, days=70)
    target = approved_target(seed, uid)
    holiday = idx[24 * 30].tz_convert("Asia/Dhaka").date()  # one holiday inside the history (D-07)
    conn.execute(
        text(
            "INSERT INTO tou_holiday_calendar_entries (holiday_date, name, add_reason) VALUES (:d, 'Test day', 'test')"
        ),
        {"d": holiday},
    )
    rev_at_training = val(conn, "SELECT max(revision_no) FROM tou_holiday_calendar_revisions")[0]
    coverage = declare_holiday_coverage(conn)

    with S(conn) as db:
        run = reg.request_training(
            db,
            CTX,
            su,
            settings,
            target_definition_id=target,
            pbs_id=None,
            feeder_id=feeder,
            eval_overrides=OVERRIDES,
        )
        run_id, job_id = run.id, run.job_id  # the Conflict below rolls back and expires `run`
        with pytest.raises(Conflict):  # one open run per (target, feeder)
            reg.request_training(
                db, CTX, su, settings, target_definition_id=target, pbs_id=None, feeder_id=feeder
            )
    assert val(conn, "SELECT status FROM ml_training_runs WHERE id=:r", r=run_id)[0] == "QUEUED"
    assert val(conn, "SELECT status, job_type FROM background_jobs WHERE id=:j", j=job_id) == (
        "QUEUED",
        "TRAIN",
    )

    assert process_one(sf(conn), "w-train", settings, [JobType.TRAIN], heartbeat=False) is True
    status, dhash, cutoff, error = val(
        conn,
        "SELECT status, dataset_hash, data_cutoff, error FROM ml_training_runs WHERE id=:r",
        r=run_id,
    )
    assert status == "SUCCEEDED", (
        f"training run {status}: {error}"
    )  # show WHY, not just that it failed
    assert len(dhash) == 64 and cutoff is not None
    mid, mstatus, rel, sha, evaluation, spec = val(
        conn,
        "SELECT id, status, artifact_path, artifact_sha256, evaluation, feature_spec FROM ml_model_versions "
        "WHERE training_run_id=:r",
        r=run_id,
    )
    assert mstatus == "CANDIDATE"  # training NEVER promotes
    assert sha == sha256_file(Path(settings.artifact_dir) / rel)
    assert (
        evaluation["n_folds_used"] == 2
        and spec["horizons"] == [1, 6, 24]
        and spec["hour_convention"] == "HOUR_BEGINNING"
    )
    assert val(conn, "SELECT count(*) FROM ml_model_versions WHERE status='ACTIVE'")[0] == 0
    assert (
        spec["feature_columns"][-1] == "target_is_holiday"
    )  # D-07: new models get the holiday flag
    assert (
        spec["holidays"]["calendar_revision"] == rev_at_training
        and spec["holidays"]["coverage_version"] == coverage
    )
    assert (
        evaluation["holidays"]["used"] is True
        and evaluation["holidays"]["holiday_days_in_history"] == 1
    )
    # a holiday added AFTER training counts for the forecast: forecasts use the calendar in force at the forecast moment
    conn.execute(
        text(
            "INSERT INTO tou_holiday_calendar_entries (holiday_date, name, add_reason) VALUES (:d, 'Later day', 'test')"
        ),
        {"d": holiday + timedelta(days=100)},
    )
    rev_at_forecast = val(conn, "SELECT max(revision_no) FROM tou_holiday_calendar_revisions")[0]
    assert rev_at_forecast == rev_at_training + 1

    with S(conn) as db:
        assert reg.promote_model(db, CTX, su, settings, mid, LENIENT).status == "ACTIVE"

    now = datetime.now(UTC)
    with S(conn) as db:
        assert schedule_forecasts(db, now) == 1
        assert schedule_forecasts(db, now) == 0  # same UTC hour: idempotent
        db.commit()
    assert process_one(sf(conn), "w-fc", settings, [JobType.FORECAST], heartbeat=False) is True
    result = val(conn, "SELECT result FROM background_jobs WHERE job_type='FORECAST'")[0]
    assert result["inserted"] == 3 and result["quality_status"] == "OK"
    rows = conn.execute(
        text(
            "SELECT horizon_hours, forecast_origin, target_ts, predicted_mw, lower_mw, upper_mw, "
            "data_quality_status FROM power_forecasts ORDER BY horizon_hours"
        )
    ).all()
    assert [r[0] for r in rows] == [1, 6, 24]
    pins = conn.execute(
        text(
            "SELECT DISTINCT holiday_calendar_revision, holiday_coverage_version FROM power_forecasts"
        )
    ).all()
    assert (
        pins == [(rev_at_forecast, coverage)]
        and result["holidays"]["calendar_revision"] == rev_at_forecast
    )
    for h, origin, target_ts, pred, lo, up, q in rows:
        assert origin == idx[-1] and target_ts == origin + timedelta(
            hours=h
        )  # origin = last observed interval
        assert pred >= 0 and lo is None and up is None and q == "OK"

    with S(conn) as db:  # repeating the work never duplicates rows
        again = run_forecast_job(
            db, queue.ClaimedJob(0, "FORECAST", {"model_version_id": mid}, 1, 3), settings
        )
    assert again["inserted"] == 0 and val(conn, "SELECT count(*) FROM power_forecasts")[0] == 3
    assert (
        val(
            conn,
            "SELECT count(*) FROM power_forecasts WHERE feeder_id = :f AND pbs_id IS NULL",
            f=feeder,
        )[0]
        == 3
    )

    # GF-11: the PBS forecast is the sum of its (one) feeder's forecasts: the same stored values, COMPLETE, no bounds
    with S(conn) as db:
        pbs_view = forecast_service.get_pbs_forecast(
            db, su, settings, pbs, target_definition_id=None, horizon=None
        )
    assert (
        pbs_view.availability == "OK"
        and pbs_view.target is not None
        and pbs_view.target.id == target
    )
    assert [
        (pt.horizon_hours, pt.status, pt.predicted_mw, pt.lower_mw) for pt in pbs_view.points
    ] == [(h, "COMPLETE", pred, None) for h, _o, _t, pred, _lo, _up, _q in rows]
    assert all([s.feeder_id for s in pt.sources] == [feeder] for pt in pbs_view.points)

    with S(conn) as db:
        status_report = pipeline_status(db, settings)
    assert (
        status_report["alerts"] == []
        and status_report["healthy"]
        and status_report["last_forecast_success"] is not None
    )
    assert status_report["workers"] and status_report["active_models"] == 1


def test_training_failure_paths_are_visible_and_not_retried(seed: Seed, conn: Connection) -> None:
    settings = settings_with_tmp_artifacts()
    uid, su = superuser(conn, seed)
    target = approved_target(seed, uid)
    draft = seed.one(
        "INSERT INTO ml_target_definitions (name, version, description, source_semantics, spec, "
        "feeder_aggregation, eligible_statuses, created_by) VALUES ('d', 1, 'a long enough description', "
        '\'OPERATOR_ENTERED\', CAST(\'{"type": "COLUMN", "column": "received_from_grid_mw"}\' AS jsonb), \'SUM\', '
        "CAST(:e AS text[]), :u) RETURNING id",
        e=["APPROVED"],
        u=uid,
    )
    pa, fa, aa = pbs_with_feeder(seed, "B")
    _pb, fb, _ = pbs_with_feeder(seed, "C")

    with S(conn) as db:
        with pytest.raises(Conflict):  # 1) gate at request time: DRAFT target
            reg.request_training(
                db, CTX, su, settings, target_definition_id=draft, pbs_id=None, feeder_id=fa
            )

    load_entries(conn, pa, fa, aa, uid, days=6)  # 2) far too little history
    with S(conn) as db:
        short = reg.request_training(
            db,
            CTX,
            su,
            settings,
            target_definition_id=target,
            pbs_id=None,
            feeder_id=fa,
            eval_overrides=OVERRIDES,
        )
    process_one(sf(conn), "w", settings, [JobType.TRAIN], heartbeat=False)
    status, error = val(conn, "SELECT status, error FROM ml_training_runs WHERE id=:r", r=short.id)
    assert status == "FAILED" and "InsufficientHistoryError" in error
    assert val(
        conn, "SELECT status, attempts FROM background_jobs WHERE id=:j", j=short.job_id
    ) == ("FAILED", 1)

    with S(conn) as db:  # 3) target retired after the request
        retired = reg.request_training(
            db, CTX, su, settings, target_definition_id=target, pbs_id=None, feeder_id=fb
        )
    conn.execute(
        text("UPDATE ml_target_definitions SET status='RETIRED', retired_at=now() WHERE id=:t"),
        {"t": target},
    )
    process_one(sf(conn), "w", settings, [JobType.TRAIN], heartbeat=False)
    status, error = val(
        conn, "SELECT status, error FROM ml_training_runs WHERE id=:r", r=retired.id
    )
    assert status == "FAILED" and "RETIRED" in error  # the second gate, inside the worker
    assert val(conn, "SELECT attempts FROM background_jobs WHERE id=:j", j=retired.job_id)[0] == 1
    assert val(conn, "SELECT count(*) FROM ml_model_versions")[0] == 0


def test_restart_recovery_marks_the_run_failed_when_attempts_are_exhausted(
    seed: Seed, conn: Connection
) -> None:
    settings = settings_with_tmp_artifacts()
    uid, su = superuser(conn, seed)
    _pbs, feeder, _ = pbs_with_feeder(seed, "E")
    target = approved_target(seed, uid)
    with S(conn) as db:
        run = reg.request_training(
            db, CTX, su, settings, target_definition_id=target, pbs_id=None, feeder_id=feeder
        )
        claimed = queue.claim_next(
            db, "crashed-worker", 300, [JobType.TRAIN]
        )  # a worker takes the job and then dies
        db.commit()
    assert claimed.id == run.job_id
    conn.execute(
        text(
            "UPDATE background_jobs SET lease_expires_at = now() - interval '1 minute', attempts = max_attempts "
            "WHERE id=:j"
        ),
        {"j": run.job_id},
    )
    assert (
        process_one(sf(conn), "w2", settings, [JobType.TRAIN], heartbeat=False) is False
    )  # recovered, nothing to run
    assert val(conn, "SELECT status FROM background_jobs WHERE id=:j", j=run.job_id)[0] == "FAILED"
    status, error = val(conn, "SELECT status, error FROM ml_training_runs WHERE id=:r", r=run.id)
    assert status == "FAILED" and "lease expired" in error
