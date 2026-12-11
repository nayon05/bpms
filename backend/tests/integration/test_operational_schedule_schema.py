"""Migrations 0021/0022 against REAL PostgreSQL+PostGIS (needs TEST_DATABASE_URL; skipped otherwise).

STATUS WHEN WRITTEN: NOT RUN. These tests were authored in a sandbox without PostgreSQL, SQLAlchemy or psycopg, so neither the
migrations nor these tests have ever been executed. Treat the first run as the first real verification and expect fixes.
The static counterpart (no database) is tests/unit/test_operational_schedule_migrations.py.
"""

from datetime import date

from alembic import command
from sqlalchemy import Connection, create_engine, inspect, text

from tests.integration.conftest import URL, Seed, alembic_config, expect_db_error

STD_KEY = "STANDARD-60-BEGINNING"
START = "2026-01-15 {h:02d}:00:00+06"  # a gated period start in Asia/Dhaka (+06:00)


def std_schedule_id(conn: Connection) -> int:
    return int(
        conn.execute(
            text("SELECT id FROM operational_schedules WHERE schedule_key = :k"), {"k": STD_KEY}
        ).scalar_one()
    )


def std_version_id(conn: Connection) -> int:
    return int(
        conn.execute(
            text(
                "SELECT v.id FROM operational_schedule_versions v JOIN operational_schedules s "
                "ON s.id = v.schedule_id WHERE s.schedule_key = :k AND v.version_no = 1"
            ),
            {"k": STD_KEY},
        ).scalar_one()
    )


def add_version(
    conn: Connection,
    version_no: int,
    tz: str = "Asia/Dhaka",
    day_start: int = 0,
    minutes: int = 60,
    convention: str = "BEGINNING",
    grace: int = 15,
    policy: str = "ALLOW_REASON",
) -> None:
    conn.execute(
        text(
            "INSERT INTO operational_schedule_versions (schedule_id, version_no, timezone, day_start_minute, period_minutes, "
            "period_convention, grace_minutes, late_entry_policy) VALUES (:s, :n, :tz, :d, :m, :c, :g, :p)"
        ),
        {
            "s": std_schedule_id(conn),
            "n": version_no,
            "tz": tz,
            "d": day_start,
            "m": minutes,
            "c": convention,
            "g": grace,
            "p": policy,
        },
    )


def entry_base(seed: Seed) -> tuple[int, int, int, int]:
    """(pbs, feeder, user, assignment) with an open-ended feeder assignment from 2026-01-01."""
    p = seed.pbs(seed.zone())
    f = seed.feeder(seed.grid())
    u = seed.user()
    return p, f, u, seed.assignment(f, p, "2026-01-01")


# ---- 0021: seed and capability gate ---------------------------------------------------------------------------
def test_the_standard_profile_is_seeded_and_no_pbs_is_assigned(conn: Connection) -> None:
    row = conn.execute(
        text(
            "SELECT version_no, timezone, day_start_minute, period_minutes, period_convention, grace_minutes, late_entry_policy "
            "FROM operational_schedule_versions WHERE id = :v"
        ),
        {"v": std_version_id(conn)},
    ).one()
    assert tuple(row) == (1, "Asia/Dhaka", 0, 60, "BEGINNING", 15, "ALLOW_REASON")
    assert (
        conn.execute(text("SELECT count(*) FROM pbs_operational_schedule_assignments")).scalar_one()
        == 0
    )


def test_a_second_version_with_the_same_profile_is_allowed_but_a_duplicate_number_is_not(
    conn: Connection,
) -> None:
    add_version(conn, 2)
    assert "uq_operational_schedule_version" in expect_db_error(
        conn,
        "INSERT INTO operational_schedule_versions (schedule_id, version_no, timezone, day_start_minute, period_minutes, "
        "period_convention, grace_minutes, late_entry_policy) VALUES (:s, 2, 'Asia/Dhaka', 0, 60, 'BEGINNING', 15, 'ALLOW_REASON')",
        {"s": std_schedule_id(conn)},
    )


def test_each_unsupported_profile_is_rejected_by_name(conn: Connection) -> None:
    sid = std_schedule_id(conn)
    base = (
        "INSERT INTO operational_schedule_versions (schedule_id, version_no, timezone, day_start_minute, period_minutes, "
        "period_convention, grace_minutes, late_entry_policy) VALUES (:s, 9, {})"
    )
    # 0036 (GATE-1): 30-minute, 19:30 and ENDING profiles are allowed now (test_gate_schema.py); these stay refused by name
    cases = [
        "'UTC', 0, 60, 'BEGINNING', 15, 'ALLOW_REASON'",
        "'Asia/Dhaka', 0, 60, 'BEGINNING', 10, 'ALLOW_REASON'",
        "'Asia/Dhaka', 375, 30, 'BEGINNING', 15, 'ALLOW_REASON'",
        "'Asia/Dhaka', 1170, 60, 'BEGINNING', 15, 'ALLOW_REASON'",
        "'Asia/Dhaka', 0, 20, 'BEGINNING', 15, 'ALLOW_REASON'",
    ]
    for values in cases:
        assert "ck_schedule_profile_values" in expect_db_error(
            conn, base.format(values), {"s": sid}
        ), values
    for values in (
        "'Asia/Dhaka', 0, 45, 'BEGINNING', 15, 'ALLOW_REASON'",
        "'Asia/Dhaka', 1440, 60, 'BEGINNING', 15, 'ALLOW_REASON'",
        "'Asia/Dhaka', 0, 60, 'BEGINNING', -1, 'ALLOW_REASON'",
        "'Asia/Dhaka', 0, 60, 'BEGINNING', 15, 'ALLOW'",
    ):
        assert "ck_schedule_" in expect_db_error(conn, base.format(values), {"s": sid}), (
            values
        )  # valid-shape or profile values


def test_versions_are_immutable(conn: Connection) -> None:
    vid = std_version_id(conn)
    assert "append-only" in expect_db_error(
        conn,
        "UPDATE operational_schedule_versions SET grace_minutes = 15 WHERE id = :v",
        {"v": vid},
    )
    assert "append-only" in expect_db_error(
        conn, "DELETE FROM operational_schedule_versions WHERE id = :v", {"v": vid}
    )
    assert "append-only" in expect_db_error(conn, "TRUNCATE operational_schedule_versions CASCADE")


def test_the_schedule_key_cannot_change_but_the_description_can(conn: Connection) -> None:
    sid = std_schedule_id(conn)
    assert "cannot change" in expect_db_error(
        conn, "UPDATE operational_schedules SET schedule_key = 'OTHER' WHERE id = :s", {"s": sid}
    )
    conn.execute(
        text("UPDATE operational_schedules SET description = 'edited' WHERE id = :s"), {"s": sid}
    )
    assert "ck_operational_schedule_key" in expect_db_error(
        conn, "INSERT INTO operational_schedules (schedule_key) VALUES (' x ')"
    )
    assert "uq_operational_schedule_key" in expect_db_error(
        conn, "INSERT INTO operational_schedules (schedule_key) VALUES (:k)", {"k": STD_KEY}
    )


# ---- 0021: PBS assignments --------------------------------------------------------------------------------------
def assign(conn: Connection, pbs_id: int, start: str, end: str | None = None) -> None:
    conn.execute(
        text(
            "INSERT INTO pbs_operational_schedule_assignments (pbs_id, schedule_version_id, effective_from, effective_to) "
            "VALUES (:p, :v, :s, :e)"
        ),
        {"p": pbs_id, "v": std_version_id(conn), "s": start, "e": end},
    )


def test_assignments_cannot_overlap_per_pbs_but_adjacent_periods_and_other_pbs_are_fine(
    seed: Seed, conn: Connection
) -> None:
    z = seed.zone()
    p1, p2 = seed.pbs(z, "P1"), seed.pbs(z, "P2")
    assign(conn, p1, "2026-01-01", "2026-03-31")
    assign(conn, p1, "2026-04-01", "2026-06-30")  # adjacent (inclusive bounds): allowed
    assign(conn, p2, "2026-01-01", "2026-03-31")  # same dates, other PBS: allowed
    sql = (
        "INSERT INTO pbs_operational_schedule_assignments (pbs_id, schedule_version_id, effective_from, effective_to) "
        "VALUES (:p, :v, :s, :e)"
    )
    v = std_version_id(conn)
    assert "ex_pbs_schedule_assignment_no_overlap" in expect_db_error(
        conn, sql, {"p": p1, "v": v, "s": "2026-03-31", "e": "2026-04-05"}
    )
    assign(conn, p1, "2026-08-01")  # a gap before it is allowed; open-ended
    assert "ex_pbs_schedule_assignment_no_overlap" in expect_db_error(
        conn, sql, {"p": p1, "v": v, "s": "2027-01-01", "e": None}
    )


def test_assignment_dates_and_references_are_checked(seed: Seed, conn: Connection) -> None:
    p = seed.pbs(seed.zone())
    sql = (
        "INSERT INTO pbs_operational_schedule_assignments (pbs_id, schedule_version_id, effective_from, effective_to) "
        "VALUES (:p, :v, :s, :e)"
    )
    assert "ck_pbs_schedule_assignment_dates" in expect_db_error(
        conn, sql, {"p": p, "v": std_version_id(conn), "s": "2026-05-01", "e": "2026-04-01"}
    )
    assert "violates foreign key" in expect_db_error(
        conn, sql, {"p": p, "v": 0, "s": "2026-05-01", "e": None}
    )
    assign(conn, p, "2026-01-01")
    # The delete is refused by this FK. Only PostgreSQL 18+ names the action in the message ("violates RESTRICT setting of
    # foreign key"); PostgreSQL 16 says "violates foreign key constraint". So the action itself is read from the catalog.
    fk = "pbs_operational_schedule_assignments_pbs_id_fkey"
    assert f'"{fk}"' in expect_db_error(conn, "DELETE FROM pbs WHERE id = :p", {"p": p})
    assert (
        conn.execute(
            text("SELECT confdeltype FROM pg_constraint WHERE conname = :n"), {"n": fk}
        ).scalar_one()
        == "r"
    )  # ON DELETE RESTRICT


# ---- 0022: legacy rows are untouched ------------------------------------------------------------------------------
def test_a_legacy_entry_keeps_working_and_gets_its_period_derived(
    seed: Seed, conn: Connection
) -> None:
    """Task 9 (0035): a legacy-only insert gets the U-1 period, marked period_backfilled (no schedule is assigned)."""
    p, f, u, a = entry_base(seed)
    eid = seed.entry(a, f, p, u, date="2026-01-15", hour=7)
    row = conn.execute(
        text(
            "SELECT period_start_at = TIMESTAMPTZ '2026-01-15 07:00:00+06', period_end_at - period_start_at = interval '1 hour', "
            "operational_date, period_number, schedule_version_id = :v, period_kind, is_late, late_reason, "
            "first_recorded_at = created_at, period_backfilled FROM hourly_power_entries WHERE id = :i"
        ),
        {"i": eid, "v": std_version_id(conn)},
    ).one()
    assert tuple(row) == (
        True,
        True,
        date(2026, 1, 15),
        8,
        True,
        "REGULAR",
        False,
        None,
        True,
        True,
    )
    assert (
        conn.execute(
            text("SELECT count(*) FROM pbs_operational_schedule_assignments WHERE pbs_id = :p"),
            {"p": p},
        ).scalar_one()
        == 0
    )
    assert (
        "uq_entry_assignment_period"
        in expect_db_error(  # 0036: the period instant is the identity
            conn,
            "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, entered_by) "
            "VALUES (:a, :f, :p, '2026-01-15', 7, :u)",
            {"a": a, "f": f, "p": p, "u": u},
        )
    )
    conn.execute(
        text("UPDATE hourly_power_entries SET received_from_grid_mw = 11 WHERE id = :i"), {"i": eid}
    )  # existing flows work


# ---- 0022: consistency constraints --------------------------------------------------------------------------------
def period(hour: int, version_id: int, **over: object) -> dict[str, object]:
    base = {
        "period_start_at": START.format(h=hour),
        "period_end_at": START.format(h=hour + 1) if hour < 23 else "2026-01-16 00:00:00+06",
        "operational_date": "2026-01-15",
        "period_number": hour + 1,
        "schedule_version_id": version_id,
    }
    return {**base, **over}


def test_a_gated_period_is_accepted_for_the_first_middle_and_last_hour(
    seed: Seed, conn: Connection
) -> None:
    p, f, u, a = entry_base(seed)
    v = std_version_id(conn)
    for hour in (0, 13, 23):
        seed.entry(a, f, p, u, date="2026-01-15", hour=hour, **period(hour, v))


def test_period_columns_must_be_consistent(seed: Seed, conn: Connection) -> None:
    p, f, u, a = entry_base(seed)
    v = std_version_id(conn)

    def bad(hour: int, **over: object) -> str:
        return expect_db_error(
            conn,
            "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, entered_by, "
            "period_start_at, period_end_at, operational_date, period_number, schedule_version_id) "
            "VALUES (:a, :f, :p, '2026-01-15', :h, :u, :period_start_at, :period_end_at, :operational_date, :period_number, "
            ":schedule_version_id)",
            {"a": a, "f": f, "p": p, "u": u, "h": hour, **period(hour, v, **over)},
        )

    # 0036: one trigger checks the period against the grid of its own schedule version (trg_entries_period_validate)
    for over in (
        {"period_start_at": START.format(h=6)},
        {"period_end_at": START.format(h=7)},  # not the hour / not 60 minutes
        {"operational_date": "2026-01-14"},
        {"period_number": 7},
        {"period_end_at": START.format(h=5)},
    ):
        msg = bad(5, **over)
        assert "entry period" in msg or "ck_entry_period" in msg, (over, msg)
    partial = expect_db_error(  # identity columns are all-or-none (NOT NULL since 0035)
        conn,
        "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, entered_by, period_start_at) "
        "VALUES (:a, :f, :p, '2026-01-15', 5, :u, '2026-01-15 05:00:00+06')",
        {"a": a, "f": f, "p": p, "u": u},
    )
    assert "ck_entry_period_complete" in partial or "not-null constraint" in partial
    assert "fk_entry_schedule_version" in bad(5, schedule_version_id=0)


def test_a_late_entry_needs_a_valid_reason(seed: Seed, conn: Connection) -> None:
    p, f, u, a = entry_base(seed)
    sql = (
        "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, entered_by, is_late, late_reason) "
        "VALUES (:a, :f, :p, '2026-01-15', :h, :u, true, :r)"
    )
    for hour, reason in ((1, None), (2, ""), (3, "   "), (4, "x" * 501)):
        assert "ck_entry_late_reason" in expect_db_error(
            conn, sql, {"a": a, "f": f, "p": p, "u": u, "h": hour, "r": reason}
        )
    conn.execute(text(sql), {"a": a, "f": f, "p": p, "u": u, "h": 5, "r": "meter was offline"})
    conn.execute(text(sql), {"a": a, "f": f, "p": p, "u": u, "h": 6, "r": "x" * 500})


def test_the_period_instant_is_the_unique_identity(seed: Seed, conn: Connection) -> None:
    """0036: UNIQUE (assignment_id, period_start_at) replaced the partial index and the legacy (date, hour) key."""
    p, f, u, a = entry_base(seed)
    kinds = dict(
        conn.execute(
            text(
                "SELECT conname, contype FROM pg_constraint WHERE conrelid = 'hourly_power_entries'::regclass "
                "AND conname IN ('uq_entry_assignment_period', 'uq_entry_assignment_date_hour')"
            )
        ).all()
    )
    assert kinds == {"uq_entry_assignment_period": "u"}
    v = std_version_id(conn)
    seed.entry(
        a,
        f,
        p,
        u,
        date="2026-01-16",
        hour=3,
        **period(
            3,
            v,
            period_start_at="2026-01-16 03:00:00+06",
            period_end_at="2026-01-16 04:00:00+06",
            operational_date="2026-01-16",
        ),
    )
    assert (
        "uq_entry_assignment_period"
        in expect_db_error(  # a legacy-only insert of the same hour derives the same instant
            conn,
            "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, entered_by) "
            "VALUES (:a, :f, :p, '2026-01-16', 3, :u)",
            {"a": a, "f": f, "p": p, "u": u},
        )
    )


# ---- 0022: the guard trigger -----------------------------------------------------------------------------------------
def test_period_identity_and_lateness_cannot_be_changed_once_set(
    seed: Seed, conn: Connection
) -> None:
    p, f, u, a = entry_base(seed)
    v = std_version_id(conn)
    eid = seed.entry(a, f, p, u, date="2026-01-15", hour=9, **period(9, v))
    for assignment in (
        "period_start_at = '2026-01-15 10:00:00+06'",
        "period_end_at = '2026-01-15 11:00:00+06'",
        "operational_date = '2026-01-16'",
        "period_number = 3",
        "schedule_version_id = NULL",
        "period_kind = 'TRANSITION'",
    ):
        assert "cannot change" in expect_db_error(
            conn,
            f"UPDATE hourly_power_entries SET {assignment} WHERE id = :i",  # noqa: S608 - test-owned constant SQL fragments, no outside input
            {"i": eid},
        ), assignment
    assert "cannot change" in expect_db_error(
        conn,
        "UPDATE hourly_power_entries SET is_late = true, late_reason = 'x' WHERE id = :i",
        {"i": eid},
    )
    conn.execute(
        text("UPDATE hourly_power_entries SET received_from_grid_mw = 12 WHERE id = :i"), {"i": eid}
    )  # value edits still work


def test_a_late_reason_is_immutable_once_set_and_a_null_identity_may_be_filled_once(
    seed: Seed, conn: Connection
) -> None:
    p, f, u, a = entry_base(seed)
    v = std_version_id(conn)
    late = seed.entry(
        a, f, p, u, date="2026-01-15", hour=1, is_late=True, late_reason="meter offline"
    )
    assert "cannot change" in expect_db_error(
        conn, "UPDATE hourly_power_entries SET late_reason = 'other' WHERE id = :i", {"i": late}
    )
    legacy = seed.entry(a, f, p, u, date="2026-01-15", hour=2)
    conn.execute(
        text(
            "UPDATE hourly_power_entries SET period_start_at = :s, period_end_at = :e, operational_date = :d, "
            "period_number = 3, schedule_version_id = :v WHERE id = :i"
        ),
        {"s": START.format(h=2), "e": START.format(h=3), "d": "2026-01-15", "v": v, "i": legacy},
    )  # backfill-style fill: allowed once
    assert "cannot change" in expect_db_error(
        conn, "UPDATE hourly_power_entries SET period_number = 4 WHERE id = :i", {"i": legacy}
    )


# ---- migration round trip ----------------------------------------------------------------------------------------
def test_downgrade_to_0020_removes_the_additions_and_upgrade_restores_them(migrated: None) -> None:
    """Run on a THROWAWAY database (like test_migrations): it downgrades two revisions and upgrades again."""
    cfg = alembic_config()
    command.downgrade(cfg, "0020")
    engine = create_engine(URL)  # type: ignore[arg-type]
    insp = inspect(engine)
    assert not {
        "operational_schedules",
        "operational_schedule_versions",
        "pbs_operational_schedule_assignments",
    } & set(insp.get_table_names())
    assert "period_start_at" not in {c["name"] for c in insp.get_columns("hourly_power_entries")}
    command.upgrade(cfg, "head")
    insp = inspect(engine)
    assert {
        "operational_schedules",
        "operational_schedule_versions",
        "pbs_operational_schedule_assignments",
    } <= set(insp.get_table_names())
    assert {"period_start_at", "is_late", "late_reason"} <= {
        c["name"] for c in insp.get_columns("hourly_power_entries")
    }
    engine.dispose()
