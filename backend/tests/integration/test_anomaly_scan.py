"""The ANOMALY_SCAN job against real PostgreSQL (needs TEST_DATABASE_URL; skipped otherwise)."""

from datetime import UTC, date, datetime, timedelta

import numpy as np
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.features.anomalies.scan import run_anomaly_scan_job
from app.jobs import queue
from app.jobs.queue import ClaimedJob
from app.jobs.scheduler import schedule_anomaly_scans
from app.jobs.states import JobType
from tests.integration.conftest import Seed

NOW = datetime(2026, 3, 15, 6, 0, tzinfo=UTC)  # 12:00 on 2026-03-15 in Asia/Dhaka
TODAY = date(2026, 3, 15)


def S(conn: Connection) -> Session:
    return Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)


def load(
    conn: Connection,
    assignment: int,
    feeder: int,
    pbs: int,
    user: int,
    *,
    days: int = 14,
    status: str = "APPROVED",
    overrides: dict[tuple[date, int], float] | None = None,
    start: date | None = None,
    end: date = TODAY,
    seed: int = 4,
) -> None:
    rng = np.random.default_rng(seed)
    first = start or end - timedelta(days=days - 1)
    rows = []
    for d in range((end - first).days + 1):
        day = first + timedelta(days=d)
        for hour in range(24):
            v = 50 + 10 * np.sin(2 * np.pi * hour / 24) + rng.normal(0, 0.5)
            v = (overrides or {}).get((day, hour), round(float(v), 3))
            rows.append(dict(a=assignment, f=feeder, p=pbs, d=day, h=hour, u=user, v=v, s=status))
    conn.execute(
        text(
            "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, "
            "entered_by, received_from_grid_mw, status) VALUES (:a, :f, :p, :d, :h, :u, :v, :s)"
        ),
        rows,
    )


def world(seed: Seed):  # type: ignore[no-untyped-def]
    p = seed.pbs(seed.zone("ZS"), "PS")
    f = seed.feeder(seed.grid("GS"), "FS")
    return p, f, seed.assignment(f, p, "2020-01-01"), seed.user("scan@example.test")


def scan(conn: Connection, payload: dict | None = None):  # type: ignore[no-untyped-def]
    with S(conn) as db:
        return run_anomaly_scan_job(
            db, ClaimedJob(1, "ANOMALY_SCAN", payload or {}, 1, 3), get_settings(), now=NOW
        )


def flags(conn: Connection):  # type: ignore[no-untyped-def]
    return conn.execute(
        text(
            "SELECT pbs_id, feeder_id, measure, rule, observed, status FROM anomaly_detections "
            "ORDER BY ts_start, rule"
        )
    ).all()


def test_a_recent_spike_is_flagged_once_and_a_rerun_adds_nothing(
    seed: Seed, conn: Connection
) -> None:
    p, f, a, u = world(seed)
    load(conn, a, f, p, u, overrides={(date(2026, 3, 14), 5): 400.0})
    first = scan(conn)
    assert first["flags_found"] == 1 and first["flags_new"] == 1 and first["rows_read"] > 0
    assert [(x[0], x[1], x[2], x[3], float(x[4]), x[5]) for x in flags(conn)] == [
        (p, f, "received_from_grid_mw", "SPIKE", 400.0, "OPEN")
    ]
    again = scan(conn)
    assert again["flags_found"] == 1 and again["flags_new"] == 0  # idempotent
    assert len(flags(conn)) == 1


def test_clean_data_and_old_spikes_outside_the_lookback_are_not_reported(
    seed: Seed, conn: Connection
) -> None:
    p, f, a, u = world(seed)
    load(
        conn, a, f, p, u, overrides={(date(2026, 3, 8), 5): 400.0}
    )  # 7 days ago, lookback is 3 days
    assert scan(conn)["flags_new"] == 0 and flags(conn) == []


def test_draft_entries_are_not_evidence(seed: Seed, conn: Connection) -> None:
    p, f, a, u = world(seed)
    load(conn, a, f, p, u, status="DRAFT", overrides={(date(2026, 3, 14), 5): 400.0})
    result = scan(conn)
    assert result["rows_read"] == 0 and flags(conn) == []


def test_history_is_attributed_to_the_pbs_of_that_slot(seed: Seed, conn: Connection) -> None:
    p1, f, a1, u = world(seed)
    p2 = seed.pbs(seed.zone("Z2"), "P2")
    a1_end = "2026-03-13"
    conn.execute(
        text("UPDATE feeder_pbs_assignments SET effective_to = :e WHERE id = :a"),
        {"e": a1_end, "a": a1},
    )
    a2 = seed.assignment(f, p2, "2026-03-14")
    load(
        conn,
        a1,
        f,
        p1,
        u,
        start=date(2026, 3, 2),
        end=date(2026, 3, 13),
        overrides={(date(2026, 3, 13), 7): 400.0},
    )
    load(
        conn,
        a2,
        f,
        p2,
        u,
        start=date(2026, 3, 14),
        end=TODAY,
        overrides={(date(2026, 3, 14), 5): 400.0},
    )
    scan(conn, {"lookback_days": 5})
    assert [(x[0], float(x[4])) for x in flags(conn)] == [(p1, 400.0), (p2, 400.0)]


def test_a_flat_run_inside_the_window_is_flagged_and_pbs_scoped_scan_only_reads_that_pbs(
    seed: Seed, conn: Connection
) -> None:
    p, f, a, u = world(seed)
    q = seed.pbs(seed.zone("ZQ"), "PQ")
    f2 = seed.feeder(seed.grid("GQ"), "FQ")
    a2 = seed.assignment(f2, q, "2020-01-01")
    stuck = {(date(2026, 3, 14), h): 42.0 for h in range(24)} | {
        (date(2026, 3, 15), h): 42.0 for h in range(8)
    }
    load(conn, a, f, p, u, overrides=stuck)
    load(conn, a2, f2, q, u, overrides=stuck, seed=9)
    result = scan(conn, {"pbs_id": p})
    assert result["pbs_id"] == p and result["flags_new"] >= 1
    # a stuck value on a seasonal curve may also deviate from the same-hour baseline (SPIKE flags are fine)
    assert [x[3] for x in flags(conn) if x[3] == "FLAT_RUN"] == ["FLAT_RUN"]
    assert {x[0] for x in flags(conn)} == {p}  # the other PBS was never read


def test_bad_payloads_are_rejected_without_retry(seed: Seed, conn: Connection) -> None:
    from app.jobs.states import NonRetryableError

    for payload in ({"lookback_days": 0}, {"lookback_days": 31}, {"pbs_id": "7"}):
        try:
            scan(conn, payload)
        except NonRetryableError:
            continue
        raise AssertionError(f"payload accepted: {payload}")


def test_the_job_is_audited_and_the_scheduler_is_idempotent_per_hour(
    seed: Seed, conn: Connection
) -> None:
    p, f, a, u = world(seed)
    load(conn, a, f, p, u)
    scan(conn)
    n = conn.execute(
        text("SELECT count(*) FROM audit_logs WHERE action = 'anomaly.scan_completed'")
    ).scalar_one()
    assert n == 1
    with S(conn) as db:
        assert schedule_anomaly_scans(db, NOW) == 1
        assert schedule_anomaly_scans(db, NOW + timedelta(minutes=20)) == 0  # same UTC hour
        assert schedule_anomaly_scans(db, NOW + timedelta(hours=1)) == 1
        db.commit()
    assert (
        conn.execute(
            text("SELECT count(*) FROM background_jobs WHERE job_type = 'ANOMALY_SCAN'")
        ).scalar_one()
        == 2
    )


def test_the_queue_accepts_the_new_job_type_and_a_worker_can_claim_only_that_type(
    seed: Seed, conn: Connection
) -> None:
    with S(conn) as db:
        queue.enqueue(db, JobType.ANOMALY_SCAN, {})
        queue.enqueue(db, JobType.FORECAST, {"model_version_id": 1})
        claimed = queue.claim_next(db, "w1", 300, [JobType.ANOMALY_SCAN])
        assert claimed is not None and claimed.job_type == "ANOMALY_SCAN"
        assert queue.claim_next(db, "w2", 300, [JobType.ANOMALY_SCAN]) is None


def test_pipeline_status_reports_the_last_scan_and_warns_only_when_scans_stall(
    seed: Seed, conn: Connection
) -> None:
    from app.features.forecasting.monitoring import pipeline_status

    settings = (
        get_settings()
    )  # interval 360 minutes, so "stale" means no success for 3 x 360 = 1080 minutes

    def status() -> dict:
        with S(conn) as db:
            return pipeline_status(db, settings, NOW)

    def stale(s: dict) -> bool:
        return "STALE_ANOMALY_SCANS" in {a["code"] for a in s["alerts"]}

    quiet = status()
    assert quiet["last_anomaly_scan_success"] is None and not stale(
        quiet
    )  # never scheduled: not an alarm
    with S(conn) as db:
        schedule_anomaly_scans(db, NOW)
        db.commit()
    assert stale(status())  # scheduled but nothing has succeeded yet
    conn.execute(
        text(
            "UPDATE background_jobs SET status = 'SUCCEEDED', finished_at = :t WHERE job_type = 'ANOMALY_SCAN'"
        ),
        {"t": NOW - timedelta(minutes=30)},
    )
    fresh = status()
    assert not stale(fresh) and fresh["last_anomaly_scan_success"] == NOW - timedelta(minutes=30)
    conn.execute(
        text("UPDATE background_jobs SET finished_at = :t WHERE job_type = 'ANOMALY_SCAN'"),
        {"t": NOW - timedelta(hours=19)},
    )
    assert stale(status())


def test_loss_is_scanned_and_stored_but_demand_and_zero_runs_are_not(
    seed: Seed, conn: Connection
) -> None:
    """Decision 2026-12-10: loss_mw is a scanned measure (migration 0038 lets the flag be stored); demand_mw is not scanned;
    a run of exactly 0 load shed or loss is the normal state, never a FLAT_RUN."""
    p, f, a, u = world(seed)
    rng = np.random.default_rng(5)
    zero_run = {(date(2026, 3, 13), h) for h in range(24)} | {
        (date(2026, 3, 14), h) for h in range(4)
    }  # 28 h inside the window

    def noisy(base: float, hour: int) -> float:
        return round(float(base + np.sin(hour / 4) + rng.normal(0, 0.05)), 3)

    rows = []
    for d in range(14):
        day = TODAY - timedelta(days=13 - d)
        for hour in range(24):
            z = (day, hour) in zero_run
            rows.append(
                dict(
                    a=a,
                    f=f,
                    p=p,
                    d=day,
                    h=hour,
                    u=u,
                    recv=0.0 if z else noisy(50, hour),
                    gen=noisy(20, hour),
                    shed=0.0 if z else noisy(5, hour),
                    loss=90.0 if (day, hour) == (date(2026, 3, 14), 5) else noisy(2, hour),
                )
            )
    conn.execute(
        text(
            "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, entered_by, "
            "received_from_grid_mw, local_generation_mw, loadshed_mw, loss_mw, status) "
            "VALUES (:a, :f, :p, :d, :h, :u, :recv, :gen, :shed, :loss, 'APPROVED')"
        ),
        rows,
    )
    scan(conn)
    got = [(x[2], x[3], float(x[4])) for x in flags(conn)]
    assert ("loss_mw", "SPIKE", 90.0) in got, got  # loss is scanned and storable (0038)
    runs = [(m, v) for m, r, v in got if r == "FLAT_RUN"]
    assert runs == [("received_from_grid_mw", 0.0)], (
        got
    )  # the same 28 h of 0 load shed is not a flat run; received is (unchanged)
    assert all(m != "demand_mw" for m, _, _ in got)
    assert (
        conn.execute(
            text("SELECT count(*) FROM anomaly_detections WHERE measure = 'demand_mw'")
        ).scalar_one()
        == 0
    )
