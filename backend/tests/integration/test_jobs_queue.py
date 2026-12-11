"""Job queue semantics against a real PostgreSQL (SKIP LOCKED, single TRAIN, leases, retries, recovery)."""

from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

import app.ml.tasks as tasks
from app.jobs import queue
from app.jobs.states import JobType, NonRetryableError
from app.ml.tasks import HANDLERS
from tests.integration.conftest import Seed, expect_db_error
from workers.main import process_one


def S(conn: Connection) -> Session:
    return Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)


def job(conn: Connection, sql: str, **p):  # type: ignore[no-untyped-def]
    return conn.execute(text(f"SELECT {sql} FROM background_jobs WHERE id=:id"), p).one()  # noqa: S608 - test-owned constant SQL fragments, no outside input


def test_enqueue_is_idempotent_by_key(conn: Connection) -> None:
    with S(conn) as db:
        a, created_a = queue.enqueue(
            db, JobType.FORECAST, {"model_version_id": 1}, idempotency_key="k1"
        )
        b, created_b = queue.enqueue(
            db, JobType.FORECAST, {"model_version_id": 1}, idempotency_key="k1"
        )
        c, created_c = queue.enqueue(db, JobType.FORECAST, {"model_version_id": 1})
        db.commit()
    assert a == b and created_a and not created_b and c != a and created_c
    assert (
        conn.execute(
            text("SELECT max_attempts FROM background_jobs WHERE id=:i"), {"i": a}
        ).scalar_one()
        == 3
    )


def test_claim_marks_running_with_lease_and_counts_attempts(conn: Connection) -> None:
    with S(conn) as db:
        jid, _ = queue.enqueue(db, JobType.FORECAST, {"x": 1})
        j = queue.claim_next(db, "w1", 300)
        db.commit()
    assert j is not None and j.id == jid and j.attempts == 1 and j.payload == {"x": 1}
    status, locked_by, lease = job(conn, "status, locked_by, lease_expires_at", id=jid)
    assert (status, locked_by) == ("RUNNING", "w1") and lease is not None
    with S(conn) as db:
        assert queue.claim_next(db, "w2", 300) is None  # nothing else available


def test_only_one_train_runs_at_a_time_but_forecasts_are_not_blocked(conn: Connection) -> None:
    with S(conn) as db:
        t1, _ = queue.enqueue(db, JobType.TRAIN, {"run_id": 1})
        t2, _ = queue.enqueue(db, JobType.TRAIN, {"run_id": 2})
        f1, _ = queue.enqueue(db, JobType.FORECAST, {"model_version_id": 1})
        first = queue.claim_next(db, "w1", 300, [JobType.TRAIN])
        blocked = queue.claim_next(db, "w2", 300, [JobType.TRAIN])
        forecast = queue.claim_next(db, "w2", 300)
        assert first.id == t1 and blocked is None and forecast.id == f1
        assert queue.complete(db, t1, "w1", {"ok": True})
        assert queue.claim_next(db, "w2", 300, [JobType.TRAIN]).id == t2
        db.commit()


def test_type_filter_and_future_jobs(conn: Connection) -> None:
    with S(conn) as db:
        queue.enqueue(db, JobType.TRAIN, {"run_id": 1})
        fid, _ = queue.enqueue(db, JobType.FORECAST, {"model_version_id": 1})
        later, _ = queue.enqueue(db, JobType.FORECAST, {"model_version_id": 2})
        db.execute(
            text(
                "UPDATE background_jobs SET scheduled_for = now() + interval '1 hour' WHERE id=:i"
            ),
            {"i": later},
        )
        assert queue.claim_next(db, "w", 300, [JobType.FORECAST]).id == fid
        assert (
            queue.claim_next(db, "w", 300, [JobType.FORECAST]) is None
        )  # the other one is scheduled for later
        db.commit()


def test_ownership_is_enforced_for_heartbeat_complete_and_fail(conn: Connection) -> None:
    with S(conn) as db:
        jid, _ = queue.enqueue(db, JobType.FORECAST, {})
        queue.claim_next(db, "owner", 300)
        assert queue.heartbeat(db, jid, "owner", 300) and not queue.heartbeat(
            db, jid, "intruder", 300
        )
        assert not queue.complete(db, jid, "intruder", {}) and not queue.fail(
            db, jid, "intruder", "x", None
        )
        assert queue.complete(db, jid, "owner", {"done": 1})
        assert not queue.heartbeat(db, jid, "owner", 300) and not queue.complete(
            db, jid, "owner", {}
        )
        db.commit()
    assert job(conn, "status, result", id=jid)[0] == "SUCCEEDED"


def test_retry_with_backoff_then_final_failure(conn: Connection) -> None:
    with S(conn) as db:
        jid, _ = queue.enqueue(db, JobType.FORECAST, {})
        queue.claim_next(db, "w", 300)
        assert queue.fail(db, jid, "w", "db blip", 60)
        assert queue.claim_next(db, "w", 300) is None  # backoff: not claimable yet
        db.execute(
            text(
                "UPDATE background_jobs SET scheduled_for = now() - interval '1 second' WHERE id=:i"
            ),
            {"i": jid},
        )
        again = queue.claim_next(db, "w", 300)
        assert again.id == jid and again.attempts == 2
        assert queue.fail(db, jid, "w", "bad input", None)
        db.commit()
    status, error = job(conn, "status, error", id=jid)
    assert status == "FAILED" and error == "bad input"


def test_expired_leases_are_requeued_or_failed(conn: Connection) -> None:
    with S(conn) as db:
        a, _ = queue.enqueue(db, JobType.FORECAST, {})
        b, _ = queue.enqueue(db, JobType.FORECAST, {})
        queue.claim_next(db, "dead", 300)
        queue.claim_next(db, "dead", 300)
        db.execute(
            text("UPDATE background_jobs SET lease_expires_at = now() - interval '1 minute'")
        )
        db.execute(text("UPDATE background_jobs SET attempts = max_attempts WHERE id=:i"), {"i": b})
        recovered = {jid: action for jid, _t, action in queue.recover_expired(db)}
        db.commit()
    assert recovered == {a: "REQUEUE", b: "FAIL"}
    assert (
        job(conn, "status, locked_by", id=a) == ("QUEUED", None)
        and job(conn, "status", id=b)[0] == "FAILED"
    )


def test_db_forbids_two_running_train_jobs(conn: Connection) -> None:
    conn.execute(
        text(
            "INSERT INTO background_jobs (job_type, status, locked_by, lease_expires_at) "
            "VALUES ('TRAIN', 'RUNNING', 'a', now() + interval '1 hour')"
        )
    )
    expect_db_error(
        conn,
        "INSERT INTO background_jobs (job_type, status, locked_by, lease_expires_at) "
        "VALUES ('TRAIN', 'RUNNING', 'b', now() + interval '1 hour')",
    )
    expect_db_error(
        conn, "INSERT INTO background_jobs (job_type, status) VALUES ('FORECAST', 'RUNNING')"
    )  # needs a lease


def sf(conn: Connection):  # type: ignore[no-untyped-def]
    return lambda: S(conn)


def test_worker_loop_success_retry_and_non_retryable_paths(conn: Connection, seed: Seed) -> None:
    from app.config import get_settings

    settings, original = get_settings(), dict(HANDLERS)
    try:
        HANDLERS["FORECAST"] = lambda db, j, s: {"ran": j.id}
        with S(conn) as db:
            ok, _ = queue.enqueue(db, JobType.FORECAST, {})
            db.commit()
        assert process_one(sf(conn), "w", settings, heartbeat=False) is True
        assert job(conn, "status, result", id=ok)[0] == "SUCCEEDED"
        assert process_one(sf(conn), "w", settings, heartbeat=False) is False  # queue empty

        def boom(db, j, s):  # type: ignore[no-untyped-def]
            raise RuntimeError("transient")

        HANDLERS["FORECAST"] = boom
        with S(conn) as db:
            retry, _ = queue.enqueue(db, JobType.FORECAST, {})
            db.commit()
        process_one(sf(conn), "w", settings, heartbeat=False)
        status, error = job(conn, "status, error", id=retry)
        assert (
            status == "QUEUED" and "RuntimeError: transient" in error
        )  # retried later with backoff

        def refuse(db, j, s):  # type: ignore[no-untyped-def]
            raise NonRetryableError("bad artifact")

        HANDLERS["FORECAST"] = refuse
        with S(conn) as db:
            dead, _ = queue.enqueue(db, JobType.FORECAST, {})
            db.commit()
        process_one(sf(conn), "w", settings, heartbeat=False)
        assert job(conn, "status, attempts", id=dead) == (
            "FAILED",
            1,
        )  # no retry for non-retryable errors
    finally:
        HANDLERS.update(original)


def test_training_run_stays_in_sync_with_its_job(conn: Connection, seed: Seed) -> None:
    z = seed.zone()
    p = seed.pbs(z)
    u = seed.user()
    from tests.integration.ml_helpers import approved_target

    tid = approved_target(seed, u)
    run = seed.one(
        "INSERT INTO ml_training_runs (target_definition_id, pbs_id, status, requested_by, date_from, date_to, "
        "model_name) VALUES (:t, :p, 'RUNNING', :u, '2026-01-01', '2026-02-01', 'hist_gbr') RETURNING id",
        t=tid,
        p=p,
        u=u,
    )
    with S(conn) as db:
        jid, _ = queue.enqueue(db, JobType.TRAIN, {"run_id": run})
        db.execute(text("UPDATE ml_training_runs SET job_id=:j WHERE id=:r"), {"j": jid, "r": run})
        tasks.sync_run_with_job(db, jid, "REQUEUE", "worker lease expired")
        assert (
            db.execute(
                text("SELECT status FROM ml_training_runs WHERE id=:r"), {"r": run}
            ).scalar_one()
            == "QUEUED"
        )
        tasks.sync_run_with_job(db, jid, "FAIL", "boom")
        row = db.execute(
            text("SELECT status, error, finished_at FROM ml_training_runs WHERE id=:r"), {"r": run}
        ).one()
        assert row[0] == "FAILED" and row[1] == "boom" and row[2] is not None
        db.commit()
