"""As-of reconstruction and historical attribution of the dataset builder on a real PostgreSQL."""

from datetime import date, datetime

import pandas as pd
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from app.ml.dataset import DatasetConfig
from app.ml.extract import build_dataset, extract_coverage
from tests.integration.conftest import Seed, expect_db_error

D = date
SPEC = {"type": "COLUMN", "column": "received_from_grid_mw"}


def cfg(*statuses: str) -> DatasetConfig:
    return DatasetConfig(
        target_spec=SPEC,
        feeder_aggregation="SUM",
        eligible_statuses=statuses or ("APPROVED", "CORRECTED"),
        hour_convention="HOUR_BEGINNING",
    )


def now(conn: Connection) -> datetime:
    return conn.execute(text("SELECT clock_timestamp()")).scalar_one()


def tick(conn: Connection) -> None:
    conn.execute(text("SELECT pg_sleep(0.05)"))


def build(conn: Connection, c: DatasetConfig, pbs: int, d_from: date, d_to: date, as_of: datetime):  # type: ignore[no-untyped-def]
    with Session(bind=conn, join_transaction_mode="create_savepoint") as s:
        return build_dataset(s, c, [pbs], d_from, d_to, as_of)


def slot(res, day: date, hour: int):  # type: ignore[no-untyped-def]
    f = res.frame
    return f[(f.entry_date == pd.Timestamp(day)) & (f.entry_hour == hour)].iloc[0]


def world(seed: Seed):  # type: ignore[no-untyped-def]
    z = seed.zone()
    p = seed.pbs(z)
    f = seed.feeder(seed.grid())
    a = seed.assignment(f, p, "2025-12-01")
    return p, f, a, seed.user()


def test_value_as_known_at_cutoff(seed: Seed, conn: Connection) -> None:
    p, f, a, u = world(seed)
    e = seed.entry(
        a, f, p, u, date="2026-01-15", hour=0, status="APPROVED", received_from_grid_mw=10
    )
    t1 = now(conn)
    tick(conn)
    conn.execute(
        text(
            "UPDATE hourly_power_entries SET status='CORRECTED', received_from_grid_mw=20 WHERE id=:e"
        ),
        {"e": e},
    )
    late = seed.entry(
        a, f, p, u, date="2026-01-15", hour=1, status="APPROVED", received_from_grid_mw=7
    )
    t2 = now(conn)
    before = build(conn, cfg(), p, D(2026, 1, 15), D(2026, 1, 15), t1)
    after = build(conn, cfg(), p, D(2026, 1, 15), D(2026, 1, 15), t2)
    assert slot(before, D(2026, 1, 15), 0).value == 10.0  # the later correction is NOT visible
    assert (
        slot(before, D(2026, 1, 15), 1).status == "MISSING"
    )  # entry created after the cutoff does not exist yet
    assert slot(after, D(2026, 1, 15), 0).value == 20.0
    assert slot(after, D(2026, 1, 15), 1).value == 7.0 and late
    assert before.meta["dataset_hash"] != after.meta["dataset_hash"]
    again = build(conn, cfg(), p, D(2026, 1, 15), D(2026, 1, 15), t1)
    assert again.meta["dataset_hash"] == before.meta["dataset_hash"]  # reproducible


def test_latest_known_status_decides_eligibility(seed: Seed, conn: Connection) -> None:
    p, f, a, u = world(seed)
    e = seed.entry(a, f, p, u, date="2026-01-15", hour=0, status="DRAFT", received_from_grid_mw=4)
    conn.execute(text("UPDATE hourly_power_entries SET status='SUBMITTED' WHERE id=:e"), {"e": e})
    ta = now(conn)
    tick(conn)
    conn.execute(
        text("UPDATE hourly_power_entries SET status='DRAFT' WHERE id=:e"), {"e": e}
    )  # returned to draft
    tb = now(conn)
    c = cfg("SUBMITTED")
    assert (
        slot(build(conn, c, p, D(2026, 1, 15), D(2026, 1, 15), ta), D(2026, 1, 15), 0).value == 4.0
    )
    gone = slot(build(conn, c, p, D(2026, 1, 15), D(2026, 1, 15), tb), D(2026, 1, 15), 0)
    assert gone.status == "MISSING"  # an older eligible revision never leaks


def test_history_is_attributed_to_the_pbs_of_each_period(seed: Seed, conn: Connection) -> None:
    za, zb = seed.zone("ZA"), seed.zone("ZB")
    pa, pb = seed.pbs(za, "PA"), seed.pbs(zb, "PB")
    f = seed.feeder(seed.grid())
    old = seed.assignment(f, pa, "2025-12-01", "2026-01-10")
    new = seed.assignment(f, pb, "2026-01-11")
    u = seed.user()
    seed.entry(old, f, pa, u, date="2026-01-10", hour=0, status="APPROVED", received_from_grid_mw=3)
    seed.entry(new, f, pb, u, date="2026-01-11", hour=0, status="APPROVED", received_from_grid_mw=9)
    t = now(conn)
    ra = build(conn, cfg(), pa, D(2026, 1, 9), D(2026, 1, 12), t)
    rb = build(conn, cfg(), pb, D(2026, 1, 9), D(2026, 1, 12), t)
    assert (
        ra.frame.entry_date.max() == pd.Timestamp(D(2026, 1, 10))
        and slot(ra, D(2026, 1, 10), 0).value == 3.0
    )
    assert (
        rb.frame.entry_date.min() == pd.Timestamp(D(2026, 1, 11))
        and slot(rb, D(2026, 1, 11), 0).value == 9.0
    )
    assert ra.coverage_changes[pa] == [] and rb.coverage_changes[pb] == []


def test_assignments_created_after_the_cutoff_are_ignored(seed: Seed, conn: Connection) -> None:
    as_of = now(conn)
    tick(conn)
    p, f, a, u = world(seed)  # created AFTER the cutoff
    with Session(bind=conn, join_transaction_mode="create_savepoint") as s:
        frame, _exact = extract_coverage(s, [p], D(2026, 1, 1), D(2026, 1, 31), as_of)
        assert frame.empty
    assert build(conn, cfg(), p, D(2026, 1, 1), D(2026, 1, 3), as_of).frame.empty


def coverage(conn: Connection, pbs: int, as_of: datetime):  # type: ignore[no-untyped-def]
    with Session(bind=conn, join_transaction_mode="create_savepoint") as s:
        return extract_coverage(s, [pbs], D(2026, 1, 1), D(2026, 1, 31), as_of)


def test_c8_a_truncation_after_the_cutoff_is_not_visible_at_the_cutoff(
    seed: Seed, conn: Connection
) -> None:
    za, zb = seed.zone("CA"), seed.zone("CB")
    pa, pb = seed.pbs(za, "CPA"), seed.pbs(zb, "CPB")
    f = seed.feeder(seed.grid())
    a = seed.assignment(f, pa, "2025-12-01")  # open-ended
    tick(conn)
    before = now(conn)
    tick(conn)
    conn.execute(
        text("UPDATE feeder_pbs_assignments SET effective_to = '2026-01-10' WHERE id=:a"), {"a": a}
    )
    seed.assignment(f, pb, "2026-01-11")
    after = now(conn)
    frame, exact = coverage(conn, pa, before)
    assert (
        exact and len(frame) == 1 and frame.iloc[0].effective_to is None
    )  # as it was: still open-ended
    assert coverage(conn, pb, before)[0].empty  # the successor did not exist yet
    frame, _ = coverage(conn, pa, after)
    assert frame.iloc[0].effective_to == D(2026, 1, 10)  # and as it is later
    assert len(coverage(conn, pb, after)[0]) == 1


def test_c8_a_deleted_assignment_still_exists_for_earlier_cutoffs(
    seed: Seed, conn: Connection
) -> None:
    z = seed.zone("CD")
    p = seed.pbs(z, "CDP")
    f = seed.feeder(seed.grid())
    a = seed.assignment(f, p, "2025-12-01", "2026-02-01")
    tick(conn)
    before = now(conn)
    tick(conn)
    conn.execute(text("DELETE FROM feeder_pbs_assignments WHERE id=:a"), {"a": a})
    after = now(conn)
    assert len(coverage(conn, p, before)[0]) == 1
    assert coverage(conn, p, after)[0].empty
    ops = [
        r[0]
        for r in conn.execute(
            text(
                "SELECT operation FROM feeder_pbs_assignment_revisions "
                "WHERE assignment_id=:a ORDER BY revision_no"
            ),
            {"a": a},
        )
    ]
    assert ops == ["INSERT", "DELETE"]


def test_c8_revisions_record_changes_only_and_are_append_only(seed: Seed, conn: Connection) -> None:
    z = seed.zone("CR")
    p = seed.pbs(z, "CRP")
    f = seed.feeder(seed.grid())
    a = seed.assignment(f, p, "2025-12-01")
    conn.execute(
        text("UPDATE feeder_pbs_assignments SET updated_at = now() WHERE id=:a"), {"a": a}
    )  # no real change
    conn.execute(
        text("UPDATE feeder_pbs_assignments SET effective_to = '2026-03-01' WHERE id=:a"), {"a": a}
    )
    rows = conn.execute(
        text(
            "SELECT revision_no, operation, effective_to FROM feeder_pbs_assignment_revisions "
            "WHERE assignment_id=:a ORDER BY revision_no"
        ),
        {"a": a},
    ).all()
    assert [(r[0], r[1]) for r in rows] == [(1, "INSERT"), (2, "UPDATE")] and rows[1][2] == D(
        2026, 3, 1
    )
    for sql in (
        "UPDATE feeder_pbs_assignment_revisions SET pbs_id = pbs_id",
        "DELETE FROM feeder_pbs_assignment_revisions",
        "TRUNCATE feeder_pbs_assignment_revisions",
    ):
        assert "append-only" in expect_db_error(conn, sql), (
            sql
        )  # raises if the statement was allowed


def test_c8_assignments_without_any_revision_at_the_cutoff_are_flagged_inexact(
    seed: Seed, conn: Connection
) -> None:
    z = seed.zone("CL")
    p = seed.pbs(z, "CLP")
    f = seed.feeder(seed.grid())
    a = seed.assignment(f, p, "2025-12-01")
    as_of = now(conn)
    # Simulate an assignment from before the revision log existed: its revisions are gone, only the row remains.
    conn.execute(
        text(
            "ALTER TABLE feeder_pbs_assignment_revisions DISABLE TRIGGER trg_assignment_revisions_append_only"
        )
    )
    conn.execute(
        text("DELETE FROM feeder_pbs_assignment_revisions WHERE assignment_id=:a"), {"a": a}
    )
    conn.execute(
        text(
            "ALTER TABLE feeder_pbs_assignment_revisions ENABLE TRIGGER trg_assignment_revisions_append_only"
        )
    )
    frame, exact = coverage(conn, p, as_of)
    assert len(frame) == 1 and exact is False  # falls back to current values, says so
    assert (
        build(conn, cfg(), p, D(2026, 1, 1), D(2026, 1, 2), as_of).meta["assignment_history_exact"]
        is False
    )
