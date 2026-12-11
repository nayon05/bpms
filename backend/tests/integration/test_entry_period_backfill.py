"""Task 9 / U-1: migration 0034 fills the period of legacy entries as hour-beginning, records the provenance, changes nothing else
and is undone exactly by its downgrade. Runs on a THROWAWAY database (downgrades to 0033; removes its own rows at the end)."""

from datetime import UTC, datetime

from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine

from tests.integration.conftest import URL, Seed, alembic_config, expect_db_error

_COLS = (
    "period_start_at, period_end_at, operational_date, period_number, schedule_version_id, first_recorded_at, "
    "updated_at, created_at, entry_date, entry_hour, status, received_from_grid_mw, loss_mw"
)


def _legacy_world(c: Connection) -> dict[str, int]:
    """Three PBS, a feeder reassigned between two of them, legacy entries at hours 0, 12 and 23, and one entry written the new
    way (with a period) that the backfill must leave alone."""
    s = Seed(c)
    z, g = s.zone(), s.grid()
    p1, p2, p3 = s.pbs(z, "P1"), s.pbs(z, "P2"), s.pbs(z, "P3")
    f1, f2 = s.feeder(g, "F1"), s.feeder(g, "F2")
    u = s.user()
    a1 = s.assignment(f1, p1, "2025-01-01", "2026-01-10")
    a2 = s.assignment(f1, p2, "2026-01-11")  # reassigned: adjacent period, next day
    a3 = s.assignment(f2, p3, "2025-01-01")
    ids: dict[str, int] = {}
    # loss_mw NULL = unknown history
    ids["h0"] = s.entry(a1, f1, p1, u, date="2026-01-10", hour=0, loss_mw=None)
    ids["h23"] = s.entry(a1, f1, p1, u, date="2026-01-10", hour=23, loss_mw=None)
    ids["h12"] = s.entry(a2, f1, p2, u, date="2026-01-11", hour=12, loss_mw=None)
    ids["p3"] = s.entry(a3, f2, p3, u, date="2026-01-11", hour=5, loss_mw=None)
    c.execute(
        text("UPDATE hourly_power_entries SET status='SUBMITTED' WHERE id=:i"), {"i": ids["p3"]}
    )
    c.execute(
        text("UPDATE hourly_power_entries SET status='APPROVED' WHERE id=:i"), {"i": ids["p3"]}
    )
    v1 = s.schedule_version(1)
    ids["new"] = s.entry(
        a3,
        f2,
        p3,
        u,
        date="2026-01-12",
        hour=7,
        loss_mw=None,
        period_start_at=datetime(2026, 1, 12, 1, 0, tzinfo=UTC),  # 07:00 Asia/Dhaka (UTC+6)
        period_end_at=datetime(2026, 1, 12, 2, 0, tzinfo=UTC),
        operational_date="2026-01-12",
        period_number=8,
        schedule_version_id=v1,
        first_recorded_at=datetime(2026, 1, 12, 2, 5, tzinfo=UTC),
    )
    ids["v1"] = v1
    return ids


_PURGE_ORDER = (
    "hourly_power_entry_revisions",
    "hourly_power_entries",
    "feeder_pbs_assignment_revisions",
    "feeder_pbs_assignments",
    "feeders",
    "grids",
    "pbs",
    "zones",
    "users",
)


def _purge(engine: Engine) -> None:
    """Remove this test's committed rows (the database starts empty of them: the session fixture only migrates). The append-only
    and guard triggers are switched off for these DELETEs only, inside one transaction, as the owner of the THROWAWAY database.
    A downgrade to base is not an option: 0025 rightly refuses to drop revision columns holding recorded receive times."""
    with engine.begin() as c:
        for t in _PURGE_ORDER:
            c.execute(text(f"ALTER TABLE {t} DISABLE TRIGGER USER"))
        for t in _PURGE_ORDER:
            c.execute(text(f"DELETE FROM {t}"))  # noqa: S608 - fixed table names from _PURGE_ORDER
        for t in _PURGE_ORDER:
            c.execute(text(f"ALTER TABLE {t} ENABLE TRIGGER USER"))


def _rows(c: Connection, flag: bool = False) -> dict[int, dict[str, object]]:
    cols = _COLS + (", period_backfilled" if flag else "")  # the column exists only from 0034
    sql = f"SELECT id, {cols} FROM hourly_power_entries"  # noqa: S608 - constant column list
    return {r["id"]: dict(r) for r in c.execute(text(sql)).mappings()}


def test_backfill_is_hour_beginning_provenanced_and_reversible(migrated: None) -> None:
    cfg = alembic_config()
    command.downgrade(cfg, "0033")
    engine = create_engine(URL)  # type: ignore[arg-type]
    try:
        with engine.connect() as c:
            assert c.execute(text("SELECT count(*) FROM hourly_power_entries")).scalar_one() == 0, (
                "needs an empty test database"
            )
        with engine.begin() as c:
            ids = _legacy_world(c)
            before = _rows(c)
            revisions_before = c.execute(
                text("SELECT count(*) FROM hourly_power_entry_revisions")
            ).scalar_one()
        assert sum(r["period_start_at"] is None for r in before.values()) == 4

        command.upgrade(cfg, "0034")
        with engine.connect() as c:
            after = _rows(c, flag=True)
            # 1. hour-beginning, Asia/Dhaka (UTC+6, no DST): hour H of D = [D H:00, D H+1:00) local
            expect = {
                "h0": datetime(2026, 1, 9, 18, tzinfo=UTC),
                "h23": datetime(2026, 1, 10, 17, tzinfo=UTC),
                "h12": datetime(2026, 1, 11, 6, tzinfo=UTC),
                "p3": datetime(2026, 1, 10, 23, tzinfo=UTC),
            }
            for key, start in expect.items():
                r = after[ids[key]]
                assert r["period_start_at"] == start, key
                assert (r["period_end_at"] - start).total_seconds() == 3600  # type: ignore[operator]
                assert (
                    r["operational_date"] == r["entry_date"]
                    and r["period_number"] == r["entry_hour"] + 1
                )  # type: ignore[operator]
                assert r["schedule_version_id"] == ids["v1"] and r["period_backfilled"] is True
                assert (
                    r["first_recorded_at"] == r["created_at"]
                )  # the row's own time, never the migration time
            # 2. the entry written the new way is untouched and not marked as backfilled
            assert after[ids["new"]] == {**before[ids["new"]], "period_backfilled": False}
            # 3. nothing else changed: values, statuses, legacy key, updated_at; no revision written
            for i, b in before.items():
                for col in (
                    "entry_date",
                    "entry_hour",
                    "status",
                    "received_from_grid_mw",
                    "loss_mw",
                    "updated_at",
                    "created_at",
                ):
                    assert after[i][col] == b[col], (i, col)
            assert (
                c.execute(text("SELECT count(*) FROM hourly_power_entry_revisions")).scalar_one()
                == revisions_before
            )
            # 4. verification queries of the data-model plan return 0
            for sql in (
                "SELECT count(*) FROM hourly_power_entries WHERE period_start_at IS NULL",
                "SELECT count(*) FROM hourly_power_entries WHERE entry_date <> operational_date OR entry_hour <> period_number - 1",
                "SELECT count(*) FROM (SELECT 1 FROM hourly_power_entries GROUP BY assignment_id, period_start_at "
                "HAVING count(*) > 1) d",
                "SELECT count(*) FROM hourly_power_entries e JOIN feeder_pbs_assignments a ON a.id = e.assignment_id "
                "WHERE e.period_start_at < (a.effective_from::timestamp AT TIME ZONE 'Asia/Dhaka') OR (a.effective_to IS NOT NULL "
                "AND e.period_start_at >= ((a.effective_to + 1)::timestamp AT TIME ZONE 'Asia/Dhaka'))",
            ):
                assert c.execute(text(sql)).scalar_one() == 0, sql
            # 5. no PBS got an operational schedule assignment (U-7: never assigned automatically)
            assert (
                c.execute(
                    text("SELECT count(*) FROM pbs_operational_schedule_assignments")
                ).scalar_one()
                == 0
            )

        command.downgrade(cfg, "0033")
        with engine.connect() as c:
            undone = _rows(c)
        assert undone == before  # exact undo, including updated_at
    finally:
        _purge(engine)  # first: 0039 refuses to upgrade over this test's role-less seed user
        command.upgrade(cfg, "head")
        engine.dispose()


def test_provenance_cannot_be_claimed_or_rewritten(conn: Connection, seed: Seed) -> None:
    z, g = seed.zone(), seed.grid()
    p, f, u = seed.pbs(z), seed.feeder(g), seed.user()
    a = seed.assignment(f, p, "2025-01-01")
    v1 = seed.schedule_version(1)
    msg = expect_db_error(
        conn,
        "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, entered_by, "
        "period_start_at, period_end_at, operational_date, period_number, schedule_version_id, period_backfilled) "
        "VALUES (:a, :f, :p, '2026-01-05', 3, :u, '2026-01-05 03:00+06', '2026-01-05 04:00+06', '2026-01-05', 4, :v, "
        "true)",
        {"a": a, "f": f, "p": p, "u": u, "v": v1},
    )
    assert (
        "cannot be marked as backfilled" in msg
    )  # a row with its own period cannot claim a derived one
    legacy = seed.entry(
        a, f, p, u, date="2026-01-05", hour=4
    )  # a legacy-only writer: the period is derived (0035)
    assert "provenance cannot change" in expect_db_error(
        conn,
        "UPDATE hourly_power_entries SET period_backfilled = false WHERE id = :i",
        {"i": legacy},
    )
    new = seed.entry(
        a,
        f,
        p,
        u,
        date="2026-01-05",
        hour=5,
        period_start_at=datetime(2026, 1, 4, 23, tzinfo=UTC),
        period_end_at=datetime(2026, 1, 5, 0, tzinfo=UTC),
        operational_date="2026-01-05",
        period_number=6,
        schedule_version_id=v1,
    )
    assert "provenance cannot change" in expect_db_error(
        conn, "UPDATE hourly_power_entries SET period_backfilled = true WHERE id = :i", {"i": new}
    )
