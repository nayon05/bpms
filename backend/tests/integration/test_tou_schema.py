"""Migration 0023 (TOU data model) against REAL PostgreSQL+PostGIS (needs TEST_DATABASE_URL; skipped otherwise).

STATUS WHEN WRITTEN: NOT RUN. Authored in a sandbox without PostgreSQL, SQLAlchemy or psycopg: neither the migration nor these
tests have ever been executed. Treat the first run as the first real verification and expect fixes.
The static counterpart (no database) is tests/unit/test_tou_schedule_migration.py.
Band ranges below are FIXTURES chosen to exercise the rules; they are not business values.
"""

from alembic import command
from sqlalchemy import Connection, create_engine, inspect, text

from tests.integration.conftest import URL, Seed, alembic_config, expect_db_error

TABLES = {
    "tou_schedules",
    "tou_schedule_versions",
    "tou_time_bands",
    "tou_holiday_calendar_entries",
    "pbs_tou_schedule_assignments",
}


def new_version(conn: Connection, key: str = "T1", version_no: int = 1) -> int:
    sid = conn.execute(
        text("SELECT id FROM tou_schedules WHERE schedule_key = :k"), {"k": key}
    ).scalar()
    if sid is None:
        sid = conn.execute(
            text("INSERT INTO tou_schedules (schedule_key) VALUES (:k) RETURNING id"), {"k": key}
        ).scalar_one()
    return int(
        conn.execute(
            text(
                "INSERT INTO tou_schedule_versions (tou_schedule_id, version_no, timezone) "
                "VALUES (:s, :n, 'Asia/Dhaka') RETURNING id"
            ),
            {"s": sid, "n": version_no},
        ).scalar_one()
    )


def band(
    conn: Connection, vid: int, day_type: str, category: str, start: int, duration: int
) -> None:
    conn.execute(
        text(
            "INSERT INTO tou_time_bands (tou_schedule_version_id, day_type, category, start_minute, duration_minutes) "
            "VALUES (:v, :d, :c, :s, :n)"
        ),
        {"v": vid, "d": day_type, "c": category, "s": start, "n": duration},
    )


def normal_day(conn: Connection, vid: int) -> None:
    """FIXTURE: 23:00-06:00 super-off-peak (crosses midnight), 06:00-17:00 off-peak, 17:00-23:00 peak."""
    band(conn, vid, "NORMAL", "SUPER_OFF_PEAK", 1380, 420)
    band(conn, vid, "NORMAL", "OFF_PEAK", 360, 660)
    band(conn, vid, "NORMAL", "PEAK", 1020, 360)


ACTIVATE = "UPDATE tou_schedule_versions SET status = 'ACTIVE', activated_at = now() WHERE id = :v"


def activate(conn: Connection, vid: int) -> None:
    conn.execute(text(ACTIVATE), {"v": vid})


def active_version(conn: Connection, key: str = "A1") -> int:
    vid = new_version(conn, key)
    normal_day(conn, vid)
    activate(conn, vid)
    return vid


# ---- structure and band validity ----------------------------------------------------------------------------------
def test_nothing_is_seeded_and_a_new_version_is_a_draft(conn: Connection) -> None:
    assert not conn.execute(
        text("SELECT count(*) FROM tou_schedules")
    ).scalar_one()  # no default ranges, no default schedule
    vid = new_version(conn)
    assert (
        conn.execute(
            text("SELECT status FROM tou_schedule_versions WHERE id = :v"), {"v": vid}
        ).scalar_one()
        == "DRAFT"
    )


def test_band_values_are_checked(conn: Connection) -> None:
    vid = new_version(conn)
    sql = (
        "INSERT INTO tou_time_bands (tou_schedule_version_id, day_type, category, start_minute, duration_minutes) "
        "VALUES (:v, :d, :c, :s, :n)"
    )
    for params, name in (
        ({"d": "WEEKEND", "c": "PEAK", "s": 0, "n": 60}, "ck_tou_band_day_type"),
        ({"d": "NORMAL", "c": "SHOULDER", "s": 0, "n": 60}, "ck_tou_band_category"),
        ({"d": "NORMAL", "c": "PEAK", "s": 1440, "n": 60}, "ck_tou_band_start"),
        ({"d": "NORMAL", "c": "PEAK", "s": -1, "n": 60}, "ck_tou_band_start"),
        ({"d": "NORMAL", "c": "PEAK", "s": 0, "n": 0}, "ck_tou_band_duration"),
        ({"d": "NORMAL", "c": "PEAK", "s": 0, "n": 1441}, "ck_tou_band_duration"),
    ):
        assert name in expect_db_error(conn, sql, {"v": vid, **params}), params
    band(conn, vid, "NORMAL", "PEAK", 0, 60)
    assert "uq_tou_band_start" in expect_db_error(
        conn, sql, {"v": vid, "d": "NORMAL", "c": "OFF_PEAK", "s": 0, "n": 30}
    )


def test_version_rules_and_the_key(conn: Connection) -> None:
    sid_msg = expect_db_error(conn, "INSERT INTO tou_schedules (schedule_key) VALUES (' x ')")
    assert "ck_tou_schedule_key" in sid_msg
    vid = new_version(conn, "K")
    sid = conn.execute(
        text("SELECT tou_schedule_id FROM tou_schedule_versions WHERE id = :v"), {"v": vid}
    ).scalar_one()
    assert "uq_tou_schedule_version" in expect_db_error(
        conn,
        "INSERT INTO tou_schedule_versions (tou_schedule_id, version_no, timezone) VALUES (:s, 1, 'Asia/Dhaka')",
        {"s": sid},
    )
    assert "ck_tou_version_timezone" in expect_db_error(
        conn,
        "INSERT INTO tou_schedule_versions (tou_schedule_id, version_no, timezone) VALUES (:s, 2, 'UTC')",
        {"s": sid},
    )
    assert "ck_tou_version_activation" in expect_db_error(
        conn,
        "INSERT INTO tou_schedule_versions (tou_schedule_id, version_no, timezone, status) VALUES (:s, 3, 'Asia/Dhaka', 'ACTIVE')",
        {"s": sid},
    )
    assert "cannot change" in expect_db_error(
        conn, "UPDATE tou_schedules SET schedule_key = 'OTHER' WHERE id = :s", {"s": sid}
    )
    conn.execute(text("UPDATE tou_schedules SET description = 'edited' WHERE id = :s"), {"s": sid})


# ---- activation: full-day coverage ----------------------------------------------------------------------------------------
def test_activation_requires_normal_bands_covering_the_day_exactly_once(conn: Connection) -> None:
    empty = new_version(conn, "E")
    assert "NORMAL bands must cover" in expect_db_error(
        conn, ACTIVATE, {"v": empty}
    )  # no bands at all
    gap = new_version(conn, "G")
    band(conn, gap, "NORMAL", "SUPER_OFF_PEAK", 1380, 420)
    band(conn, gap, "NORMAL", "OFF_PEAK", 360, 660)  # 17:00-23:00 missing
    assert "NORMAL bands must cover" in expect_db_error(conn, ACTIVATE, {"v": gap})
    overlap = new_version(conn, "O")
    normal_day(conn, overlap)
    band(
        conn, overlap, "NORMAL", "PEAK", 1000, 60
    )  # overlaps 16:40-17:00 with off-peak and 17:00-17:40 with peak
    assert "NORMAL bands must cover" in expect_db_error(conn, ACTIVATE, {"v": overlap})
    ok = new_version(conn, "OK")
    normal_day(conn, ok)  # includes a band crossing midnight
    activate(conn, ok)
    assert (
        conn.execute(
            text("SELECT status FROM tou_schedule_versions WHERE id = :v"), {"v": ok}
        ).scalar_one()
        == "ACTIVE"
    )


def test_a_single_all_day_band_is_a_valid_schedule(conn: Connection) -> None:
    vid = new_version(conn)
    band(conn, vid, "NORMAL", "PEAK", 0, 1440)
    activate(conn, vid)


def test_holiday_bands_are_optional_but_must_cover_the_day_when_present(conn: Connection) -> None:
    partial = new_version(conn, "P")
    normal_day(conn, partial)
    band(conn, partial, "HOLIDAY", "SUPER_OFF_PEAK", 0, 720)  # 12:00-24:00 missing
    assert "HOLIDAY bands must cover" in expect_db_error(conn, ACTIVATE, {"v": partial})
    band(conn, partial, "HOLIDAY", "OFF_PEAK", 720, 720)
    activate(conn, partial)
    only_holiday = new_version(conn, "H")
    band(conn, only_holiday, "HOLIDAY", "PEAK", 0, 1440)
    assert "NORMAL bands must cover" in expect_db_error(
        conn, ACTIVATE, {"v": only_holiday}
    )  # NORMAL is mandatory


# ---- lifecycle and immutability -------------------------------------------------------------------------------------------
def test_an_active_version_is_frozen_and_only_moves_to_retired(conn: Connection) -> None:
    vid = active_version(conn)
    assert "only change while" in expect_db_error(
        conn,
        "INSERT INTO tou_time_bands (tou_schedule_version_id, day_type, category, start_minute, duration_minutes) "
        "VALUES (:v, 'HOLIDAY', 'PEAK', 0, 1440)",
        {"v": vid},
    )
    assert "only change while" in expect_db_error(
        conn,
        "UPDATE tou_time_bands SET category = 'PEAK' WHERE tou_schedule_version_id = :v",
        {"v": vid},
    )
    assert "only change while" in expect_db_error(
        conn, "DELETE FROM tou_time_bands WHERE tou_schedule_version_id = :v", {"v": vid}
    )
    assert "immutable" in expect_db_error(
        conn, "UPDATE tou_schedule_versions SET description = 'x' WHERE id = :v", {"v": vid}
    )
    assert "DRAFT TOU schedule version can be deleted" in expect_db_error(
        conn, "DELETE FROM tou_schedule_versions WHERE id = :v", {"v": vid}
    )
    assert "identity cannot change" in expect_db_error(
        conn, "UPDATE tou_schedule_versions SET version_no = 9 WHERE id = :v", {"v": vid}
    )
    assert "illegal" in expect_db_error(
        conn, "UPDATE tou_schedule_versions SET status = 'DRAFT' WHERE id = :v", {"v": vid}
    )
    assert "immutable" in expect_db_error(
        conn, "UPDATE tou_schedule_versions SET activated_at = NULL WHERE id = :v", {"v": vid}
    )
    conn.execute(
        text("UPDATE tou_schedule_versions SET status = 'RETIRED' WHERE id = :v"), {"v": vid}
    )
    assert "illegal" in expect_db_error(
        conn, "UPDATE tou_schedule_versions SET status = 'ACTIVE' WHERE id = :v", {"v": vid}
    )


def test_a_draft_cannot_skip_to_retired_and_truncate_is_refused(conn: Connection) -> None:
    vid = new_version(conn)
    assert "illegal" in expect_db_error(
        conn,
        "UPDATE tou_schedule_versions SET status = 'RETIRED', activated_at = now() WHERE id = :v",
        {"v": vid},
    )
    for table in ("tou_schedule_versions", "tou_time_bands", "tou_holiday_calendar_entries"):
        assert "append-only" in expect_db_error(conn, f"TRUNCATE {table} CASCADE"), table


def test_a_draft_can_be_edited_and_deleted_after_its_bands_are_removed(conn: Connection) -> None:
    vid = new_version(conn)
    normal_day(conn, vid)
    conn.execute(
        text(
            "UPDATE tou_time_bands SET category = 'PEAK' WHERE tou_schedule_version_id = :v AND start_minute = 360"
        ),
        {"v": vid},
    )
    conn.execute(
        text("UPDATE tou_schedule_versions SET description = 'work in progress' WHERE id = :v"),
        {"v": vid},
    )
    # Bands still reference it. Only PostgreSQL 18+ names the action in the message; PostgreSQL 16 does not, so the action is
    # read from the catalog.
    fk = "tou_time_bands_tou_schedule_version_id_fkey"
    assert f'"{fk}"' in expect_db_error(
        conn, "DELETE FROM tou_schedule_versions WHERE id = :v", {"v": vid}
    )
    assert (
        conn.execute(
            text("SELECT confdeltype FROM pg_constraint WHERE conname = :n"), {"n": fk}
        ).scalar_one()
        == "r"
    )  # ON DELETE RESTRICT
    conn.execute(text("DELETE FROM tou_time_bands WHERE tou_schedule_version_id = :v"), {"v": vid})
    conn.execute(text("DELETE FROM tou_schedule_versions WHERE id = :v"), {"v": vid})


# ---- holiday calendar --------------------------------------------------------------------------------------------------------
def test_the_holiday_calendar_is_append_only(conn: Connection) -> None:
    hid = conn.execute(
        text(
            "INSERT INTO tou_holiday_calendar_entries (holiday_date, name) VALUES ('2026-12-16', 'Victory Day') "
            "RETURNING id"
        )
    ).scalar_one()
    assert "uq_tou_holiday_active_date" in expect_db_error(
        conn,
        "INSERT INTO tou_holiday_calendar_entries (holiday_date, name) VALUES ('2026-12-16', 'again')",
    )
    assert "ck_tou_holiday_revoked" in expect_db_error(
        conn, "UPDATE tou_holiday_calendar_entries SET revoked_at = now() WHERE id = :i", {"i": hid}
    )  # a reason is required
    for change in ("name = 'renamed'", "holiday_date = '2026-12-17'"):
        assert "can only be revoked" in expect_db_error(
            conn,
            f"UPDATE tou_holiday_calendar_entries SET {change} WHERE id = :i",  # noqa: S608 - test-owned constant SQL fragments, no outside input
            {"i": hid},
        )
    assert "append-only" in expect_db_error(
        conn, "DELETE FROM tou_holiday_calendar_entries WHERE id = :i", {"i": hid}
    )
    conn.execute(
        text(
            "UPDATE tou_holiday_calendar_entries SET revoked_at = now(), revoke_reason = 'declared in error' WHERE id = :i"
        ),
        {"i": hid},
    )
    assert "can only be revoked" in expect_db_error(
        conn,
        "UPDATE tou_holiday_calendar_entries SET revoked_at = now(), revoke_reason = 'again' WHERE id = :i",
        {"i": hid},
    )
    conn.execute(
        text(
            "INSERT INTO tou_holiday_calendar_entries (holiday_date, name) VALUES ('2026-12-16', 'Victory Day')"
        )
    )  # re-add after revoke


# ---- PBS assignments ------------------------------------------------------------------------------------------------------------
def assign(conn: Connection, pbs_id: int, vid: int, start: str, end: str | None = None) -> None:
    conn.execute(
        text(
            "INSERT INTO pbs_tou_schedule_assignments (pbs_id, tou_schedule_version_id, effective_from, effective_to) "
            "VALUES (:p, :v, :s, :e)"
        ),
        {"p": pbs_id, "v": vid, "s": start, "e": end},
    )


def test_only_an_active_version_can_be_assigned_to_a_pbs(seed: Seed, conn: Connection) -> None:
    p = seed.pbs(seed.zone())
    draft = new_version(conn, "D")
    sql = "INSERT INTO pbs_tou_schedule_assignments (pbs_id, tou_schedule_version_id, effective_from) VALUES (:p, :v, '2026-01-01')"
    assert "only an ACTIVE" in expect_db_error(conn, sql, {"p": p, "v": draft})
    retired = active_version(conn, "R")
    conn.execute(
        text("UPDATE tou_schedule_versions SET status = 'RETIRED' WHERE id = :v"), {"v": retired}
    )
    assert "only an ACTIVE" in expect_db_error(conn, sql, {"p": p, "v": retired})
    live = active_version(conn, "L")
    assign(conn, p, live, "2026-01-01", "2026-03-31")
    assert (
        "only an ACTIVE"
        in expect_db_error(  # moving an existing assignment to a non-active version is refused too
            conn,
            "UPDATE pbs_tou_schedule_assignments SET tou_schedule_version_id = :v WHERE pbs_id = :p",
            {"v": draft, "p": p},
        )
    )
    conn.execute(
        text(
            "UPDATE pbs_tou_schedule_assignments SET effective_to = '2026-04-30' WHERE pbs_id = :p"
        ),
        {"p": p},
    )  # dates may change


def test_assignments_cannot_overlap_per_pbs_adjacent_and_other_pbs_are_fine(
    seed: Seed, conn: Connection
) -> None:
    z = seed.zone()
    p1, p2 = seed.pbs(z, "P1"), seed.pbs(z, "P2")
    v = active_version(conn)
    assign(conn, p1, v, "2026-01-01", "2026-03-31")
    assign(conn, p1, v, "2026-04-01", "2026-06-30")  # adjacent (inclusive bounds)
    assign(conn, p2, v, "2026-01-01", "2026-03-31")  # other PBS, same dates
    sql = (
        "INSERT INTO pbs_tou_schedule_assignments (pbs_id, tou_schedule_version_id, effective_from, effective_to) "
        "VALUES (:p, :v, :s, :e)"
    )
    assert "ex_pbs_tou_assignment_no_overlap" in expect_db_error(
        conn, sql, {"p": p1, "v": v, "s": "2026-03-31", "e": "2026-04-05"}
    )
    assert "ck_pbs_tou_assignment_dates" in expect_db_error(
        conn, sql, {"p": p2, "v": v, "s": "2026-09-01", "e": "2026-08-01"}
    )
    assign(conn, p1, v, "2026-08-01")
    assert "ex_pbs_tou_assignment_no_overlap" in expect_db_error(
        conn, sql, {"p": p1, "v": v, "s": "2027-01-01", "e": None}
    )


# ---- migration round trip -------------------------------------------------------------------------------------------------------
def test_downgrade_to_0022_removes_the_tou_tables_and_upgrade_restores_them(migrated: None) -> None:
    """Run on a THROWAWAY database (like test_migrations): it downgrades one revision and upgrades again."""
    cfg = alembic_config()
    command.downgrade(cfg, "0022")
    engine = create_engine(URL)  # type: ignore[arg-type]
    assert not TABLES & set(inspect(engine).get_table_names())
    with engine.connect() as c:
        assert not c.execute(
            text(
                "SELECT count(*) FROM pg_proc WHERE proname IN ('tou_version_is_covered', 'trg_tou_version_guard', "
                "'trg_tou_band_guard', 'trg_tou_holiday_guard', 'trg_pbs_tou_assignment_guard', "
                "'trg_tou_key_immutable')"
            )
        ).scalar_one()
    command.upgrade(cfg, "head")
    assert TABLES <= set(inspect(engine).get_table_names())
    engine.dispose()
