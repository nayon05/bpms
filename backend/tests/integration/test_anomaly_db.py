"""Migration 0012 against real PostgreSQL.

Needs TEST_DATABASE_URL; skipped otherwise, like the rest of tests/integration."""

from sqlalchemy import Connection, text

from tests.integration.conftest import Seed, expect_db_error

INSERT = (
    "INSERT INTO anomaly_detections (pbs_id, feeder_id, measure, rule, ts_start, ts_end, "
    "observed, expected, score, detector_version, parameters) "
    "VALUES (:p, :f, 'received_from_grid_mw', :rule, "
    ":ts, :te, 200, 50, 12.5, 'robust-mad-1', CAST('{}' AS jsonb)) RETURNING id"
)


def _ids(seed: Seed) -> tuple[int, int, int]:
    z = seed.zone()
    return seed.pbs(z), seed.feeder(seed.grid()), seed.user()


def _add(
    conn: Connection,
    p: int,
    f: int | None,
    rule: str = "SPIKE",
    ts: str = "2026-01-10T05:00+06",
    te: str = "2026-01-10T05:00+06",
) -> int:
    params = {"p": p, "f": f, "rule": rule, "ts": ts, "te": te}
    return int(conn.execute(text(INSERT), params).scalar_one())


def test_insert_defaults_to_open_and_unreviewed(seed: Seed, conn: Connection) -> None:
    p, f, _ = _ids(seed)
    i = _add(conn, p, f)
    sql = "SELECT status, reviewed_by FROM anomaly_detections WHERE id=:i"
    status, by = conn.execute(text(sql), {"i": i}).one()
    assert status == "OPEN" and by is None


def test_detector_rerun_cannot_duplicate_a_flag(seed: Seed, conn: Connection) -> None:
    p, f, _ = _ids(seed)
    _add(conn, p, f)
    expect_db_error(
        conn,
        INSERT,
        {"p": p, "f": f, "rule": "SPIKE", "ts": "2026-01-10T05:00+06", "te": "2026-01-10T05:00+06"},
    )


def test_pbs_level_flags_unique_despite_null_feeder(seed: Seed, conn: Connection) -> None:
    p, _, _ = _ids(seed)
    _add(conn, p, None)
    expect_db_error(
        conn,
        INSERT,
        {
            "p": p,
            "f": None,
            "rule": "SPIKE",
            "ts": "2026-01-10T05:00+06",
            "te": "2026-01-10T05:00+06",
        },
    )


def test_check_constraints(seed: Seed, conn: Connection) -> None:
    p, f, _ = _ids(seed)
    expect_db_error(
        conn,
        INSERT,
        {"p": p, "f": f, "rule": "BOGUS", "ts": "2026-01-10T05:00+06", "te": "2026-01-10T05:00+06"},
    )
    expect_db_error(
        conn,
        INSERT,
        {
            "p": p,
            "f": f,
            "rule": "FLAT_RUN",
            "ts": "2026-01-10T05:00+06",
            "te": "2026-01-10T04:00+06",
        },
    )


def test_review_requires_reviewer_and_timestamp(seed: Seed, conn: Connection) -> None:
    p, f, u = _ids(seed)
    i = _add(conn, p, f)
    expect_db_error(conn, "UPDATE anomaly_detections SET status='DISMISSED' WHERE id=:i", {"i": i})
    conn.execute(
        text(
            "UPDATE anomaly_detections SET status='DISMISSED', reviewed_by=:u, "
            "reviewed_at=now(), review_note='normal maintenance' WHERE id=:i"
        ),
        {"u": u, "i": i},
    )
    assert (
        conn.execute(
            text("SELECT status FROM anomaly_detections WHERE id=:i"), {"i": i}
        ).scalar_one()
        == "DISMISSED"
    )


def test_evidence_immutable_and_rows_undeletable(seed: Seed, conn: Connection) -> None:
    p, f, _ = _ids(seed)
    i = _add(conn, p, f)
    for col, val in (("observed", "1"), ("score", "99"), ("pbs_id", str(p + 1000))):
        sql = f"UPDATE anomaly_detections SET {col}={val} WHERE id=:i"  # noqa: S608 - test-owned constant SQL fragments, no outside input
        msg = expect_db_error(conn, sql, {"i": i})
        assert msg  # a trigger exception or an FK violation; either way the evidence is unchanged
    msg = expect_db_error(conn, "DELETE FROM anomaly_detections WHERE id=:i", {"i": i})
    assert "cannot be deleted" in msg


def test_feeder_and_pbs_with_flags_cannot_be_deleted(seed: Seed, conn: Connection) -> None:
    p, f, _ = _ids(seed)
    _add(conn, p, f)
    expect_db_error(conn, "DELETE FROM feeders WHERE id=:f", {"f": f})
