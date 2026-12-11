"""The MAINTENANCE job against real PostgreSQL (needs TEST_DATABASE_URL; skipped otherwise).

What matters most is what is KEPT: live and revoked-but-unexpired refresh tokens, unfinished jobs, jobs a training
run points to, recent rows, and every forecast unless forecast retention is explicitly enabled.
"""

import os
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.features.maintenance.purge import purge_forecasts, run_maintenance_job
from app.jobs.queue import ClaimedJob
from app.jobs.scheduler import schedule_maintenance
from app.jobs.states import NonRetryableError
from tests.integration.conftest import Seed, expect_db_error
from tests.integration.ml_helpers import (
    approved_target,
    model_version,
    settings_with_tmp_artifacts,
    training_run,
)

NOW = datetime(2026, 3, 15, 6, 0, tzinfo=UTC)


def S(conn: Connection) -> Session:
    return Session(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False)


def ago(days: float) -> datetime:
    return NOW - timedelta(days=days)


def run(conn: Connection, **overrides):  # type: ignore[no-untyped-def]
    settings = get_settings().model_copy(update=overrides)
    with S(conn) as db:
        return run_maintenance_job(db, ClaimedJob(1, "MAINTENANCE", {}, 1, 3), settings, now=NOW)


def ids(conn: Connection, sql: str) -> set[int]:
    return {int(r[0]) for r in conn.execute(text(sql)).all()}


def token(
    conn: Connection, user: int, name: str, *, expires: datetime, revoked: datetime | None = None
) -> int:
    return int(
        conn.execute(
            text(
                "INSERT INTO refresh_tokens (user_id, token_hash, family_id, expires_at, revoked_at) "
                "VALUES (:u, :h, gen_random_uuid(), :e, :r) RETURNING id"
            ),
            {"u": user, "h": name.ljust(64, "0"), "e": expires, "r": revoked},
        ).scalar_one()
    )


def job(
    conn: Connection, key: str, status: str, finished: datetime | None, job_type: str = "FORECAST"
) -> int:
    lease = (
        {"lb": "w1", "le": NOW + timedelta(hours=1)}
        if status == "RUNNING"
        else {"lb": None, "le": None}
    )
    return int(
        conn.execute(
            text(
                "INSERT INTO background_jobs (job_type, status, idempotency_key, finished_at, locked_by, lease_expires_at) "
                "VALUES (:t, :s, :k, :f, :lb, :le) RETURNING id"
            ),
            {"t": job_type, "s": status, "k": key, "f": finished, **lease},
        ).scalar_one()
    )


def test_expired_tokens_are_purged_after_the_grace_period_and_live_ones_are_kept(
    seed: Seed, conn: Connection
) -> None:
    u = seed.user("tok@example.test")
    old = token(conn, u, "old", expires=ago(40))  # expired 40 days ago > 30: purge
    recent = token(conn, u, "recent", expires=ago(10))  # expired 10 days ago: keep (grace period)
    live = token(conn, u, "live", expires=NOW + timedelta(days=5))  # live: keep
    revoked = token(
        conn, u, "revoked", expires=NOW + timedelta(days=5), revoked=ago(1)
    )  # reuse detection needs it
    out = run(conn)
    assert out["deleted"]["refresh_tokens"] == 1
    assert ids(conn, "SELECT id FROM refresh_tokens") >= {recent, live, revoked}
    assert old not in ids(conn, "SELECT id FROM refresh_tokens")


def test_only_finished_jobs_past_their_age_are_purged(seed: Seed, conn: Connection) -> None:
    ok_old = job(conn, "k1", "SUCCEEDED", ago(40))
    ok_new = job(conn, "k2", "SUCCEEDED", ago(5))
    bad_mid = job(conn, "k3", "FAILED", ago(40))  # failures are kept 90 days
    bad_old = job(conn, "k4", "FAILED", ago(100))
    cancelled_old = job(conn, "k5", "CANCELLED", ago(100))
    queued = job(conn, "k6", "QUEUED", None)
    running = job(conn, "k7", "RUNNING", None)
    out = run(conn)
    left = ids(conn, "SELECT id FROM background_jobs")
    assert {ok_old, bad_old, cancelled_old}.isdisjoint(left)
    assert {ok_new, bad_mid, queued, running} <= left
    assert out["deleted"]["jobs"] == 3


def test_a_job_that_a_training_run_points_to_is_never_deleted(seed: Seed, conn: Connection) -> None:
    u = seed.user("run@example.test")
    p = seed.pbs(seed.zone("ZM"), "PM")
    t = approved_target(seed, u, "maint")
    run_id = training_run(seed, t, p, u)
    train_job = job(conn, "k-train", "SUCCEEDED", ago(400), job_type="TRAIN")
    conn.execute(
        text("UPDATE ml_training_runs SET job_id = :j WHERE id = :r"), {"j": train_job, "r": run_id}
    )
    plain = job(conn, "k-plain", "SUCCEEDED", ago(400))
    run(conn)
    left = ids(conn, "SELECT id FROM background_jobs")
    assert train_job in left and plain not in left


def test_stale_worker_rows_are_purged_and_recent_ones_kept(conn: Connection) -> None:
    conn.execute(
        text(
            "INSERT INTO worker_status (worker_id, job_types, last_seen_at) VALUES "
            "('old', 'ALL', :o), ('fresh', 'ALL', :f)"
        ),
        {"o": ago(10), "f": ago(0.1)},
    )
    out = run(conn)
    left = {r[0] for r in conn.execute(text("SELECT worker_id FROM worker_status")).all()}
    assert "old" not in left and "fresh" in left and out["deleted"]["worker_status"] >= 1


def _forecast(conn: Connection, p: int, t: int, m: int, origin: datetime, horizon: int) -> None:
    conn.execute(
        text(
            "INSERT INTO power_forecasts (pbs_id, target_definition_id, model_version_id, forecast_origin, target_ts, "
            "horizon_hours, predicted_mw, input_cutoff, data_quality_status) VALUES "
            "(:p, :t, :m, :o, :ts, :h, 10, :o, 'OK')"
        ),
        {
            "p": p,
            "t": t,
            "m": m,
            "o": origin,
            "ts": origin + timedelta(hours=horizon),
            "h": horizon,
        },
    )


def _forecast_world(seed: Seed) -> tuple[int, int, int]:
    u = seed.user("fc@example.test")
    p = seed.pbs(seed.zone("ZF"), "PF")
    t = approved_target(seed, u, "fc")
    m = model_version(seed, settings_with_tmp_artifacts(), t, p, u, real_artifact=False)
    return p, t, m


def test_forecasts_are_kept_by_default(seed: Seed, conn: Connection) -> None:
    p, t, m = _forecast_world(seed)
    _forecast(conn, p, t, m, ago(500), 1)
    out = run(conn)
    assert out["deleted"]["forecasts"] is None
    assert conn.execute(text("SELECT count(*) FROM power_forecasts")).scalar_one() == 1


def test_forecast_retention_removes_only_forecasts_older_than_the_window(
    seed: Seed, conn: Connection
) -> None:
    p, t, m = _forecast_world(seed)
    _forecast(conn, p, t, m, ago(100), 1)  # target 100 days ago: purge
    _forecast(conn, p, t, m, ago(100), 2)
    _forecast(conn, p, t, m, ago(5), 1)  # recent: keep
    out = run(conn, forecast_retention_days=60)
    assert out["deleted"]["forecasts"] == 2
    assert conn.execute(text("SELECT count(*) FROM power_forecasts")).scalar_one() == 1


def test_forecast_purge_continues_across_batches(seed: Seed, conn: Connection) -> None:
    p, t, m = _forecast_world(seed)
    for h in range(1, 6):
        _forecast(conn, p, t, m, ago(100), h)
    with S(conn) as db:
        assert purge_forecasts(db, ago(60), batch=2) == 5
    assert conn.execute(text("SELECT count(*) FROM power_forecasts")).scalar_one() == 0


def test_a_rerun_deletes_nothing_more_and_each_run_is_audited(seed: Seed, conn: Connection) -> None:
    u = seed.user("again@example.test")
    token(conn, u, "gone", expires=ago(40))

    def audits():
        return conn.execute(
            text("SELECT count(*) FROM audit_logs WHERE action = 'maintenance.purge_completed'")
        ).scalar_one()

    before = audits()
    first, second = run(conn), run(conn)
    assert first["deleted"]["refresh_tokens"] == 1 and second["deleted"]["refresh_tokens"] == 0
    assert audits() == before + 2


def test_protected_evidence_is_never_touched(seed: Seed, conn: Connection) -> None:
    before = {
        t: conn.execute(text(f"SELECT count(*) FROM {t}")).scalar_one()  # noqa: S608
        for t in (
            "hourly_power_entry_revisions",
            "ml_model_versions",
            "ml_training_runs",
            "anomaly_detections",
        )
    }
    run(conn, forecast_retention_days=30)
    after = {
        t: conn.execute(text(f"SELECT count(*) FROM {t}")).scalar_one()  # noqa: S608
        for t in before
    }
    assert after == before


def test_invalid_retention_settings_are_a_non_retryable_failure(conn: Connection) -> None:
    with pytest.raises(NonRetryableError, match="retention"):
        run(conn, retain_job_days=30, retain_failed_job_days=1)


def test_scheduling_is_idempotent_within_a_utc_day(conn: Connection) -> None:
    with S(conn) as db:
        assert schedule_maintenance(db, NOW) == 1
        assert schedule_maintenance(db, NOW + timedelta(hours=5)) == 0
        assert schedule_maintenance(db, NOW + timedelta(days=1)) == 1
        db.commit()  # leaving the session uncommitted rolled the jobs back
    n = conn.execute(
        text("SELECT count(*) FROM background_jobs WHERE job_type = 'MAINTENANCE'")
    ).scalar_one()
    assert n == 2


def test_the_database_accepts_the_new_job_type_and_still_rejects_unknown_ones(
    conn: Connection,
) -> None:
    conn.execute(
        text(
            "INSERT INTO background_jobs (job_type, idempotency_key) VALUES ('MAINTENANCE', 'ck-ok')"
        )
    )
    expect_db_error(
        conn, "INSERT INTO background_jobs (job_type, idempotency_key) VALUES ('BOGUS', 'ck-bad')"
    )


# ------------------------------------------------------------------------------ orphaned model files (backlog F7)


def _file(base: Path, rel: str, age_days: float) -> Path:
    path = base / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"model-bytes")
    stamp = (NOW - timedelta(days=age_days)).timestamp()
    os.utime(path, (stamp, stamp))
    return path


def _orphan_name() -> str:
    return f"model_{uuid.uuid4().hex}.json"


def _artifact_world(seed: Seed, base: Path) -> tuple[Path, str]:
    """One REAL registered model file (the only referenced one). Returns (its path, its relative path)."""
    u = seed.user("art@example.test")
    p = seed.pbs(seed.zone("ZA"), "PA")
    t = approved_target(seed, u, "art")
    settings = get_settings().model_copy(update={"artifact_dir": str(base)})
    m = model_version(seed, settings, t, p, u)  # writes the file with save_model
    rel = str(
        seed.c.execute(
            text("SELECT artifact_path FROM ml_model_versions WHERE id = :m"), {"m": m}
        ).scalar_one()
    )
    return base / rel, rel


def test_orphan_files_are_only_reported_by_default(seed: Seed, conn: Connection) -> None:
    base = Path(tempfile.mkdtemp())
    referenced, _ = _artifact_world(seed, base)
    orphan = _file(base, f"9/9/{_orphan_name()}", age_days=30)
    out = run(conn, artifact_dir=str(base), orphan_artifact_days=0)
    art = out["artifacts"]
    assert (
        art["mode"] == "report_only"
        and art["orphans_found"] == 1
        and art["deleted"] == 0
        and art["refused"] is None
    )
    assert orphan.exists() and referenced.exists()


def test_with_cleanup_enabled_only_old_unreferenced_model_files_go(
    seed: Seed, conn: Connection
) -> None:
    base = Path(tempfile.mkdtemp())
    referenced, _ = _artifact_world(seed, base)
    old = _file(base, f"9/9/{_orphan_name()}", age_days=30)
    leftover = _file(base, f"9/9/{_orphan_name()}.tmp", age_days=30)
    young = _file(base, f"9/9/{_orphan_name()}", age_days=1)
    stranger = _file(base, "9/9/notes.txt", age_days=300)
    out = run(conn, artifact_dir=str(base), orphan_artifact_days=14)
    art = out["artifacts"]
    assert art["mode"] == "delete" and art["deleted"] == 2 and art["protected_recent"] == 1
    assert not old.exists() and not leftover.exists()
    assert (
        referenced.exists() and young.exists() and stranger.exists()
    )  # in use, recent, not ours: all untouched
    assert (
        run(conn, artifact_dir=str(base), orphan_artifact_days=14)["artifacts"]["deleted"] == 0
    )  # a rerun changes nothing


def test_nothing_is_deleted_when_the_database_references_no_model_file(conn: Connection) -> None:
    base = Path(tempfile.mkdtemp())
    files = [_file(base, f"1/2/{_orphan_name()}", age_days=60) for _ in range(3)]
    art = run(conn, artifact_dir=str(base), orphan_artifact_days=14)["artifacts"]
    assert art["refused"] and art["deleted"] == 0 and all(f.exists() for f in files)


def test_a_missing_artifact_directory_is_skipped_not_an_error(conn: Connection) -> None:
    gone = Path(tempfile.gettempdir()) / f"no-such-{uuid.uuid4().hex}"
    assert "skipped" in run(conn, artifact_dir=str(gone), orphan_artifact_days=14)["artifacts"]


def test_an_invalid_orphan_setting_is_a_non_retryable_failure(conn: Connection) -> None:
    with pytest.raises(NonRetryableError, match="orphan_artifact_days"):
        run(conn, orphan_artifact_days=3)
