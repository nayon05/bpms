"""The scheduled DRIFT_CHECK job against real PostgreSQL (needs TEST_DATABASE_URL, a THROWAWAY database; skipped otherwise).

WRITTEN, NOT YET EXECUTED by the author (no PostgreSQL in the authoring sandbox). All data is SYNTHETIC pipeline-test data.
Entries: one PBS-feeder per PBS, 14 days x 24 hours of APPROVED received_from_grid_mw; target = that column (HOUR_BEGINNING).
"""

import json
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.features.forecasting.drift_job import run_drift_check_job
from app.features.forecasting.monitoring import drift_status, pipeline_status
from app.jobs import queue
from app.jobs.queue import ClaimedJob
from app.jobs.schedule import drift_check_job_key
from app.jobs.scheduler import schedule_drift_checks
from app.jobs.states import JobType
from tests.integration.conftest import Seed, expect_db_error
from tests.integration.ml_helpers import approved_target, model_version, settings_with_tmp_artifacts

DHAKA = ZoneInfo("Asia/Dhaka")
CHECK = date(2026, 3, 15)
NOW = datetime.now(UTC).replace(
    microsecond=0
)  # real clock: entries are "known" only from their real creation time (as-of rule)
DAYS = [CHECK - timedelta(days=i) for i in range(13, -1, -1)]  # the 14-day window
GOOD_EVAL = {"per_fold": [{"candidate_wape": 0.05}] * 4, "candidate": {"bias_pct": 0.0}}


def S(conn: Connection) -> Session:
    return Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)


def actual(hour: int) -> float:
    return 50.0 + hour


def world(seed: Seed, code: str):  # type: ignore[no-untyped-def]
    p = seed.pbs(seed.zone("Z" + code), code)
    f = seed.feeder(seed.grid("G" + code), "F" + code)
    return p, f, seed.assignment(f, p, "2020-01-01")


def entries(conn: Connection, p: int, f: int, a: int, u: int) -> None:
    rows = [dict(a=a, f=f, p=p, d=d, h=h, u=u, v=actual(h)) for d in DAYS for h in range(24)]
    conn.execute(
        text(
            "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, entered_by, "
            "received_from_grid_mw, status) VALUES (:a, :f, :p, :d, :h, :u, :v, 'APPROVED')"
        ),
        rows,
    )


def forecasts(conn: Connection, model: int, target: int, pbs: int, factor: float) -> None:
    rows = []
    for d in DAYS:
        for h in range(24):
            ts = datetime(d.year, d.month, d.day, h, tzinfo=DHAKA)
            rows.append(
                dict(
                    p=pbs,
                    t=target,
                    m=model,
                    o=ts - timedelta(hours=1),
                    ts=ts,
                    v=round(actual(h) * factor, 3),
                    g=NOW,
                )
            )
    conn.execute(
        text(
            "INSERT INTO power_forecasts (pbs_id, target_definition_id, model_version_id, generated_at, forecast_origin, "
            "target_ts, horizon_hours, predicted_mw, input_cutoff, data_quality_status) "
            "VALUES (:p, :t, :m, :g, :o, :ts, 1, :v, :g, 'OK')"
        ),
        rows,
    )


def scenario(seed: Seed, conn: Connection):  # type: ignore[no-untyped-def]
    """A: fine (ARCHIVED, scored). B: badly off (ACTIVE). C: ACTIVE, no forecasts. D: scored but no stored evaluation."""
    u = seed.user("drift@example.test")
    t = approved_target(seed, u)
    st = settings_with_tmp_artifacts()
    p1, f1, a1 = world(seed, "D1")
    p2, f2, a2 = world(seed, "D2")
    p3, _f3, _a3 = world(seed, "D3")
    entries(conn, p1, f1, a1, u)
    entries(conn, p2, f2, a2, u)
    ma = model_version(
        seed, st, t, p1, u, status="ARCHIVED", real_artifact=False, evaluation=GOOD_EVAL
    )
    md = model_version(seed, st, t, p1, u, status="ARCHIVED", real_artifact=False, evaluation={})
    mb = model_version(
        seed, st, t, p2, u, status="ACTIVE", real_artifact=False, evaluation=GOOD_EVAL
    )
    mc = model_version(
        seed, st, t, p3, u, status="ACTIVE", real_artifact=False, evaluation=GOOD_EVAL
    )
    forecasts(conn, ma, t, p1, 1.01)
    forecasts(conn, md, t, p1, 1.01)
    forecasts(conn, mb, t, p2, 2.0)
    return dict(a=ma, b=mb, c=mc, d=md, target=t, user=u)


def new_job(conn: Connection, payload: dict) -> int:
    """A REAL background_jobs row (model_drift_checks.job_id is a foreign key)."""
    with S(conn) as db:
        jid, _ = queue.enqueue(db, JobType.DRIFT_CHECK, payload, idempotency_key=f"test:{uuid4()}")
        db.commit()
    return jid


def run(conn: Connection, payload: dict | None = None, now: datetime | None = None):  # type: ignore[no-untyped-def]
    payload = payload or {"check_date": CHECK.isoformat()}
    jid = new_job(conn, payload)
    with S(conn) as db:
        return run_drift_check_job(
            db,
            ClaimedJob(jid, "DRIFT_CHECK", payload, 1, 3),
            get_settings(),
            now=now or datetime.now(UTC),
        )


def rows(conn: Connection) -> dict[int, dict]:
    got = (
        conn.execute(
            text(
                "SELECT model_version_id, result_status, n_matched, findings, error, window_start, window_end, checked_at, "
                "check_date FROM model_drift_checks ORDER BY model_version_id"
            )
        )
        .mappings()
        .all()
    )
    return {r["model_version_id"]: dict(r) for r in got}


def test_each_model_gets_the_honest_status_and_unassessed_models_are_never_no_drift(
    seed: Seed, conn: Connection
) -> None:
    s = scenario(seed, conn)
    out = run(conn)
    r = rows(conn)
    assert out["models"] == 4 and out["stored"] == 4 and out["failed"] == 0
    assert r[s["a"]]["result_status"] == "NO_DRIFT" and r[s["a"]]["n_matched"] == 336
    assert r[s["b"]]["result_status"] == "DRIFT_DETECTED" and r[s["b"]]["findings"]
    assert any(f["severity"] == "warning" for f in r[s["b"]]["findings"])
    assert r[s["c"]]["result_status"] == "NO_SCORED_FORECASTS" and r[s["c"]]["n_matched"] == 0
    assert r[s["d"]]["result_status"] == "NO_TRAINING_BASELINE"
    assert (r[s["a"]]["window_start"], r[s["a"]]["window_end"]) == (
        CHECK - timedelta(days=13),
        CHECK,
    )
    assert r[s["c"]]["result_status"] != "NO_DRIFT" and r[s["d"]]["result_status"] != "NO_DRIFT"


def test_rerun_and_a_duplicate_job_change_and_duplicate_nothing(
    seed: Seed, conn: Connection
) -> None:
    s = scenario(seed, conn)
    run(conn)
    first = rows(conn)
    again = run(conn, now=datetime.now(UTC) + timedelta(hours=5))
    assert again["stored"] == 0 and again["already_assessed"] == 4
    assert rows(conn) == first  # not even checked_at moved
    assert conn.execute(text("SELECT count(*) FROM model_drift_checks")).scalar_one() == 4
    nxt = run(conn, payload={"check_date": (CHECK + timedelta(days=1)).isoformat()})
    assert (
        nxt["stored"] == 4
        and conn.execute(text("SELECT count(*) FROM model_drift_checks")).scalar_one() == 8
    )
    assert s["a"] in first


def test_a_failure_placeholder_is_replaced_by_a_retry_but_an_assessed_row_is_final(
    seed: Seed, conn: Connection
) -> None:
    s = scenario(seed, conn)
    conn.execute(
        text(
            "INSERT INTO model_drift_checks (model_version_id, target_definition_id, pbs_id, check_date, window_start, "
            "window_end, result_status, policy, detector_version, error) "
            "SELECT id, target_definition_id, pbs_id, :cd, :ws, :we, 'CHECK_FAILED', CAST('{}' AS jsonb), 'drift-1', 'boom' "
            "FROM ml_model_versions WHERE id = :m"
        ),
        {"cd": CHECK, "ws": CHECK - timedelta(days=13), "we": CHECK, "m": s["a"]},
    )
    run(conn)
    r = rows(conn)
    assert r[s["a"]]["result_status"] == "NO_DRIFT" and r[s["a"]]["error"] is None
    assert "is final" in expect_db_error(
        conn,
        "UPDATE model_drift_checks SET n_matched = 1 WHERE model_version_id = :m",
        {"m": s["a"]},
    )
    assert "cannot be deleted" in expect_db_error(
        conn, "DELETE FROM model_drift_checks WHERE model_version_id = :m", {"m": s["a"]}
    )


def test_the_database_refuses_inconsistent_rows(seed: Seed, conn: Connection) -> None:
    s = scenario(seed, conn)
    base = (
        "INSERT INTO model_drift_checks (model_version_id, target_definition_id, pbs_id, check_date, window_start, window_end, "
        "result_status, policy, detector_version, error, findings) SELECT id, target_definition_id, pbs_id, :cd, :cd, :cd, :st, "
        "CAST('{}' AS jsonb), 'drift-1', :er, CAST(:fi AS jsonb) FROM ml_model_versions WHERE id = :m"
    )
    p = {"cd": CHECK, "m": s["a"], "st": "NO_DRIFT", "er": None, "fi": "[]"}
    assert "ck_drift_status" in expect_db_error(conn, base, {**p, "st": "HEALTHY"})
    assert "ck_drift_error" in expect_db_error(conn, base, {**p, "st": "CHECK_FAILED"})
    assert "ck_drift_error" in expect_db_error(conn, base, {**p, "er": "x"})
    assert "ck_drift_warning_has_findings" in expect_db_error(
        conn, base, {**p, "st": "DRIFT_DETECTED"}
    )
    assert "ck_drift_findings_array" in expect_db_error(conn, base, {**p, "fi": "{}"})


def test_the_check_is_advisory_no_model_status_forecast_or_job_other_than_its_own_changes(
    seed: Seed, conn: Connection
) -> None:
    scenario(seed, conn)
    snap = (
        "SELECT (SELECT json_agg(m ORDER BY id) FROM (SELECT id, status, promoted_at, archived_at, supersedes_id FROM ml_model_versions) m), "
        "(SELECT count(*) FROM power_forecasts), (SELECT count(*) FROM ml_training_runs), "
        "(SELECT count(*) FROM background_jobs WHERE job_type <> 'DRIFT_CHECK'), (SELECT count(*) FROM hourly_power_entries)"
    )
    before = conn.execute(text(snap)).one()
    run(conn)
    assert (
        conn.execute(text(snap)).one() == before
    )  # nothing was promoted, demoted, trained, enqueued or edited
    assert (
        conn.execute(
            text("SELECT count(*) FROM background_jobs WHERE job_type = 'DRIFT_CHECK'")
        ).scalar_one()
        == 1
    )  # only the test's own job


def test_the_scheduler_is_idempotent_per_utc_day_and_the_queue_accepts_the_type(
    seed: Seed, conn: Connection
) -> None:
    # NOW is the real clock; NOW + 9h crossed UTC midnight whenever the suite ran after 15:00 UTC. Stay inside NOW's UTC day.
    SAME_DAY_LATER = NOW.replace(hour=23, minute=59, second=59)
    assert SAME_DAY_LATER.date() == NOW.date()
    with S(conn) as db:
        assert schedule_drift_checks(db, NOW) == 1
        assert (
            schedule_drift_checks(db, SAME_DAY_LATER) == 0
        )  # same UTC day: restart / second worker
        assert schedule_drift_checks(db, NOW + timedelta(days=1)) == 1
        db.commit()
    got = conn.execute(
        text(
            "SELECT idempotency_key, payload, max_attempts FROM background_jobs WHERE job_type = 'DRIFT_CHECK' ORDER BY id"
        )
    ).all()
    assert [g[0] for g in got] == [
        drift_check_job_key(NOW),
        drift_check_job_key(NOW + timedelta(days=1)),
    ]
    assert got[0][1] == {"check_date": NOW.strftime("%Y-%m-%d")} and got[0][2] == 3
    with S(conn) as db:
        queue.enqueue(db, JobType.FORECAST, {"model_version_id": 1})
        claimed = queue.claim_next(db, "w1", 300, [JobType.DRIFT_CHECK])
        assert claimed is not None and claimed.job_type == "DRIFT_CHECK"
        again = queue.claim_next(
            db, "w2", 300, [JobType.DRIFT_CHECK]
        )  # the next day's job is a different, still-queued job
        assert again is not None and again.id != claimed.id
        assert queue.claim_next(db, "w3", 300, [JobType.DRIFT_CHECK]) is None


def test_pipeline_status_says_never_run_ok_stale_or_failed_and_findings_do_not_change_that(
    seed: Seed, conn: Connection
) -> None:
    settings = get_settings()  # interval 24 h -> stale after 48 h

    def drift() -> dict:
        with S(conn) as db:
            return drift_status(db, settings, NOW)

    never = drift()
    assert (
        never["state"] == "NEVER_RUN"
        and never["models_checked"] == 0
        and never["last_success_at"] is None
    )
    s = scenario(seed, conn)
    with S(conn) as db:
        schedule_drift_checks(db, NOW)
        db.commit()
    assert drift()["state"] == "STALE"  # scheduled, nothing has succeeded
    run(conn)
    conn.execute(
        text(
            "UPDATE background_jobs SET status = 'SUCCEEDED', finished_at = :t WHERE job_type = 'DRIFT_CHECK'"
        ),
        {"t": NOW - timedelta(hours=1)},
    )
    ok = drift()
    assert (
        ok["state"] == "OK"
        and ok["models_checked"] == 4
        and ok["counts"]["DRIFT_DETECTED"] == 1
        and ok["models_with_warnings"] == 1
    )
    assert ok["models"][0]["model_version_id"] == s["b"]  # warnings first
    assert all(isinstance(m["findings"], list) for m in ok["models"])
    conn.execute(
        text("UPDATE background_jobs SET finished_at = :t WHERE job_type = 'DRIFT_CHECK'"),
        {"t": NOW - timedelta(hours=49)},
    )
    assert drift()["state"] == "STALE"
    conn.execute(
        text(
            "UPDATE background_jobs SET status = 'FAILED', error = 'RuntimeError: x', finished_at = :t WHERE job_type = 'DRIFT_CHECK'"
        ),
        {"t": NOW - timedelta(minutes=5)},
    )
    failed = drift()
    assert failed["state"] == "FAILED" and failed["last_job_error"] == "RuntimeError: x"


def test_the_full_status_carries_the_drift_section_and_alerts_are_warnings_only_when_unmonitored(
    seed: Seed, conn: Connection
) -> None:
    scenario(seed, conn)
    run(conn)
    with S(conn) as db:
        schedule_drift_checks(db, NOW)
        db.commit()
    conn.execute(
        text(
            "UPDATE background_jobs SET status = 'SUCCEEDED', finished_at = :t WHERE job_type = 'DRIFT_CHECK'"
        ),
        {"t": NOW - timedelta(hours=1)},
    )
    with S(conn) as db:
        status = pipeline_status(db, get_settings(), NOW)
    codes = {a["code"]: a["severity"] for a in status["alerts"]}
    assert (
        status["drift"]["state"] == "OK"
        and codes.get("DRIFT_ADVISORY") == "info"
        and "STALE_DRIFT_CHECKS" not in codes
    )
    assert json.dumps(status, default=str)  # serialisable as the API returns it
