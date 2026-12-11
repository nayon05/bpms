from sqlalchemy import Connection, text

from tests.integration.conftest import Seed, expect_db_error


def base(seed: Seed) -> tuple[int, int, int, int]:
    z = seed.zone()
    p = seed.pbs(z)
    f = seed.feeder(seed.grid())
    return z, p, f, seed.user()


# ---- NOT NULL / structure -------------------------------------------------------------------
def test_pbs_requires_zone(conn: Connection) -> None:
    msg = expect_db_error(conn, "INSERT INTO pbs (code, name) VALUES ('X','X')")
    assert "zone_id" in msg


def test_feeder_requires_grid(conn: Connection) -> None:
    msg = expect_db_error(conn, "INSERT INTO feeders (code, name) VALUES ('X','X')")
    assert "grid_id" in msg


def test_geometry_srid_and_point_check(seed: Seed, conn: Connection) -> None:
    z = seed.zone()
    ok = "INSERT INTO pbs (zone_id, code, name, office_point) VALUES (:z,'A','A',ST_SetSRID(ST_MakePoint(90.4,23.8),4326))"
    conn.execute(text(ok), {"z": z})
    bad = "INSERT INTO pbs (zone_id, code, name, office_point) VALUES (:z,'B','B',ST_SetSRID(ST_MakePoint(190,23.8),4326))"
    expect_db_error(conn, bad, {"z": z})


# ---- Assignment overlap rules -----------------------------------------------------------------
def test_overlap_rejected(seed: Seed, conn: Connection) -> None:
    z, p, f, _ = base(seed)
    p2 = seed.pbs(z, "P2")
    seed.assignment(f, p, "2026-01-01", "2026-03-31")
    expect_db_error(
        conn,
        "INSERT INTO feeder_pbs_assignments (feeder_id,pbs_id,effective_from,effective_to) "
        "VALUES (:f,:p,'2026-03-31','2026-06-30')",
        {"f": f, "p": p2},
    )


def test_adjacent_allowed(seed: Seed) -> None:
    z, p, f, _ = base(seed)
    p2 = seed.pbs(z, "P2")
    seed.assignment(f, p, "2026-01-01", "2026-03-31")
    seed.assignment(f, p2, "2026-04-01")  # starts the following day: allowed


def test_open_ended_blocks_later_period(seed: Seed, conn: Connection) -> None:
    z, p, f, _ = base(seed)
    p2 = seed.pbs(z, "P2")
    seed.assignment(f, p, "2026-01-01")
    expect_db_error(
        conn,
        "INSERT INTO feeder_pbs_assignments (feeder_id,pbs_id,effective_from) "
        "VALUES (:f,:p,'2027-01-01')",
        {"f": f, "p": p2},
    )


def test_inverted_range_rejected(seed: Seed, conn: Connection) -> None:
    z, p, f, _ = base(seed)
    expect_db_error(
        conn,
        "INSERT INTO feeder_pbs_assignments (feeder_id,pbs_id,effective_from,effective_to) "
        "VALUES (:f,:p,'2026-05-01','2026-04-01')",
        {"f": f, "p": p},
    )


def test_different_feeders_may_share_dates(seed: Seed) -> None:
    z, p, f, _ = base(seed)
    f2 = seed.feeder(seed.grid("G2"), "F2")
    seed.assignment(f, p, "2026-01-01")
    seed.assignment(f2, p, "2026-01-01")


# ---- Entries --------------------------------------------------------------------------------
def test_entry_outside_assignment_rejected(seed: Seed, conn: Connection) -> None:
    z, p, f, u = base(seed)
    a = seed.assignment(f, p, "2026-01-01", "2026-03-31")
    seed.entry(a, f, p, u, date="2026-03-31")  # last inclusive day is valid
    msg = expect_db_error(
        conn,
        "INSERT INTO hourly_power_entries (assignment_id,feeder_id,pbs_id,"
        "entry_date,entry_hour,entered_by) VALUES (:a,:f,:p,'2026-04-01',0,:u)",
        {"a": a, "f": f, "p": p, "u": u},
    )
    assert "outside the effective range" in msg


def test_entry_pbs_must_match_assignment(seed: Seed, conn: Connection) -> None:
    z, p, f, u = base(seed)
    p2 = seed.pbs(z, "P2")
    a = seed.assignment(f, p, "2026-01-01")
    expect_db_error(
        conn,
        "INSERT INTO hourly_power_entries (assignment_id,feeder_id,pbs_id,entry_date,"
        "entry_hour,entered_by) VALUES (:a,:f,:p,'2026-01-02',0,:u)",
        {"a": a, "f": f, "p": p2, "u": u},
    )


def test_entry_uniqueness_hour_and_negatives(seed: Seed, conn: Connection) -> None:
    z, p, f, u = base(seed)
    a = seed.assignment(f, p, "2026-01-01")
    seed.entry(a, f, p, u, hour=5)
    ins = (
        "INSERT INTO hourly_power_entries (assignment_id,feeder_id,pbs_id,entry_date,entry_hour,"
        "entered_by{c}) VALUES (:a,:f,:p,'2026-01-15',:h,:u{v})"
    )
    args = {"a": a, "f": f, "p": p, "u": u}
    expect_db_error(conn, ins.format(c="", v=""), {**args, "h": 5})  # duplicate
    expect_db_error(conn, ins.format(c="", v=""), {**args, "h": 24})  # hour out of range
    expect_db_error(conn, ins.format(c=",loadshed_mw", v=",-1"), {**args, "h": 6})  # negative


def test_assignment_delete_and_shrink_blocked_with_entries(seed: Seed, conn: Connection) -> None:
    z, p, f, u = base(seed)
    a = seed.assignment(f, p, "2026-01-01", "2026-03-31")
    seed.entry(a, f, p, u, date="2026-02-10")
    expect_db_error(conn, "DELETE FROM feeder_pbs_assignments WHERE id=:a", {"a": a})
    expect_db_error(
        conn, "UPDATE feeder_pbs_assignments SET effective_from='2026-03-01' WHERE id=:a", {"a": a}
    )
    conn.execute(
        text("UPDATE feeder_pbs_assignments SET effective_to='2026-12-31' WHERE id=:a"), {"a": a}
    )


def test_assignment_without_entries_can_be_deleted(seed: Seed, conn: Connection) -> None:
    z, p, f, _ = base(seed)
    a = seed.assignment(f, p, "2026-01-01")
    conn.execute(text("DELETE FROM feeder_pbs_assignments WHERE id=:a"), {"a": a})


def test_historical_attribution_after_reassignment(seed: Seed, conn: Connection) -> None:
    z, p, f, u = base(seed)
    z2 = seed.zone("Z2")
    p2 = seed.pbs(z2, "P2")
    old = seed.assignment(f, p, "2026-01-01")
    e_old = seed.entry(old, f, p, u, date="2026-02-01")
    # Reassign: close current, open new (the real service does this in one transaction).
    conn.execute(
        text("UPDATE feeder_pbs_assignments SET effective_to='2026-02-28' WHERE id=:a"), {"a": old}
    )
    new = seed.assignment(f, p2, "2026-03-01")
    e_new = seed.entry(new, f, p2, u, date="2026-03-05")
    rows = dict(
        conn.execute(
            text(
                "SELECT e.id, z.code FROM hourly_power_entries e JOIN pbs b ON b.id=e.pbs_id "
                "JOIN zones z ON z.id=b.zone_id"
            )
        ).all()
    )
    assert rows[e_old] == "Z1" and rows[e_new] == "Z2"


# ---- Revisions & audit ------------------------------------------------------------------------
def test_revisions_written_and_immutable(seed: Seed, conn: Connection) -> None:
    z, p, f, u = base(seed)
    a = seed.assignment(f, p, "2026-01-01")
    e = seed.entry(a, f, p, u)
    # DEM-1 (0037): demand_mw is never written directly, so a component exercises the revision log
    conn.execute(
        text("UPDATE hourly_power_entries SET received_from_grid_mw=99, updated_by=:u WHERE id=:e"),
        {"u": u, "e": e},
    )
    conn.execute(
        text("UPDATE hourly_power_entries SET version=version+1 WHERE id=:e"), {"e": e}
    )  # no value change
    revs = conn.execute(
        text(
            "SELECT revision_no, received_from_grid_mw FROM hourly_power_entry_revisions "
            "WHERE entry_id=:e ORDER BY revision_no"
        ),
        {"e": e},
    ).all()
    assert [(r[0], int(r[1])) for r in revs] == [(1, 10), (2, 99)]
    expect_db_error(
        conn, "UPDATE hourly_power_entry_revisions SET demand_mw=1 WHERE entry_id=:e", {"e": e}
    )
    expect_db_error(conn, "DELETE FROM hourly_power_entry_revisions WHERE entry_id=:e", {"e": e})


def test_audit_log_append_only(seed: Seed, conn: Connection) -> None:
    conn.execute(text("INSERT INTO audit_logs (action, entity_type) VALUES ('t','x')"))
    expect_db_error(conn, "UPDATE audit_logs SET action='y'")
    expect_db_error(conn, "DELETE FROM audit_logs")
    expect_db_error(conn, "TRUNCATE audit_logs")


def test_seed_roles_present(conn: Connection) -> None:
    names = {r[0] for r in conn.execute(text("SELECT name FROM roles"))}
    assert {"SUPER_ADMIN", "PBS_ADMIN", "PBS_OPERATOR", "PBS_REPORT_VIEWER"} <= names


# ---- Phase 5: entry state guard (migration 0009) ---------------------------------------------------
def _entry(seed: Seed):  # type: ignore[no-untyped-def]
    z, p, f, u = base(seed)
    a = seed.assignment(f, p, "2026-01-01")
    return seed.entry(a, f, p, u), p, u


def test_guard_rejects_illegal_status_jump(seed: Seed, conn: Connection) -> None:
    e, _, _ = _entry(seed)
    msg = expect_db_error(
        conn, "UPDATE hourly_power_entries SET status='APPROVED' WHERE id=:e", {"e": e}
    )
    assert "DRAFT to APPROVED" in msg


def test_guard_blocks_value_change_unless_draft_or_correction(seed: Seed, conn: Connection) -> None:
    e, _, _ = _entry(seed)
    conn.execute(text("UPDATE hourly_power_entries SET status='SUBMITTED' WHERE id=:e"), {"e": e})
    assert "values can only change" in expect_db_error(
        conn, "UPDATE hourly_power_entries SET received_from_grid_mw=1 WHERE id=:e", {"e": e}
    )
    conn.execute(text("UPDATE hourly_power_entries SET status='APPROVED' WHERE id=:e"), {"e": e})
    expect_db_error(
        conn, "UPDATE hourly_power_entries SET received_from_grid_mw=1 WHERE id=:e", {"e": e}
    )
    # a correction (APPROVED -> CORRECTED with new values) is the one allowed path (DEM-1: components only)
    conn.execute(
        text(
            "UPDATE hourly_power_entries SET status='CORRECTED', received_from_grid_mw=77 WHERE id=:e"
        ),
        {"e": e},
    )
    conn.execute(text("UPDATE hourly_power_entries SET status='LOCKED' WHERE id=:e"), {"e": e})
    expect_db_error(
        conn, "UPDATE hourly_power_entries SET received_from_grid_mw=2 WHERE id=:e", {"e": e}
    )
    expect_db_error(
        conn,
        "UPDATE hourly_power_entries SET status='CORRECTED', received_from_grid_mw=2 WHERE id=:e",
        {"e": e},
    )
    conn.execute(
        text("UPDATE hourly_power_entries SET status='CORRECTED' WHERE id=:e"), {"e": e}
    )  # unlock, no values


def test_guard_makes_identity_immutable(seed: Seed, conn: Connection) -> None:
    e, _, _ = _entry(seed)
    for sql in (
        "UPDATE hourly_power_entries SET entry_hour=5 WHERE id=:e",
        "UPDATE hourly_power_entries SET entry_hour=NULL WHERE id=:e",
    ):  # 0036: NULL-safe (entry_hour is nullable)
        msg = expect_db_error(conn, sql, {"e": e})
        assert "identity" in msg or "entry_hour must equal period_number - 1" in msg, msg
    expect_db_error(
        conn, "UPDATE hourly_power_entries SET entry_date='2026-01-16' WHERE id=:e", {"e": e}
    )


# ---- Phase 7: ml_target_definitions guards (migration 0010) -------------------------------------------------
TARGET_SQL = (
    "INSERT INTO ml_target_definitions (name, version, description, source_semantics, spec, "
    "feeder_aggregation, eligible_statuses, created_by, status, hour_convention, approved_by, approved_at, "
    "approval_note) VALUES ('t', :v, 'a long enough description', 'OPERATOR_ENTERED', "
    "CAST(:spec AS jsonb), 'SUM', CAST(:el AS text[]), :u, :st, :hc, :ab, :aa, :an) RETURNING id"
)


def _target(seed: Seed, u: int, **kw):  # type: ignore[no-untyped-def]
    p = dict(
        v=1,
        spec='{"type": "COLUMN", "column": "demand_mw"}',
        el=["APPROVED"],
        u=u,
        st="DRAFT",
        hc=None,
        ab=None,
        aa=None,
        an=None,
    )
    p.update(kw)
    return seed.one(TARGET_SQL, **p)


def test_target_approval_requires_complete_signoff(seed: Seed, conn: Connection) -> None:
    u = seed.user()
    approved = dict(
        st="APPROVED",
        hc="HOUR_BEGINNING",
        ab=u,
        aa="2026-01-01T00:00:00+00",
        an="Signed by planning dept",
    )
    assert "ck_target_approved_fields" in expect_db_error(
        conn,
        TARGET_SQL,
        {
            **dict(
                v=1,
                spec='{"type": "COLUMN", "column": "demand_mw"}',
                el=["APPROVED"],
                u=u,
                st="APPROVED",
                hc=None,
                ab=None,
                aa=None,
                an=None,
            )
        },
    )
    for missing in ("hc", "ab", "aa", "an"):
        bad = {**approved, missing: None}
        expect_db_error(
            conn,
            TARGET_SQL,
            {
                **dict(v=1, spec='{"type": "COLUMN", "column": "demand_mw"}', el=["APPROVED"], u=u),
                **bad,
            },
        )
    expect_db_error(
        conn,
        TARGET_SQL,
        {
            **dict(v=1, spec='{"type": "COLUMN", "column": "demand_mw"}', el=["APPROVED"], u=u),
            **{**approved, "an": "too short"},
        },
    )
    _target(seed, u, **approved)  # complete sign-off is accepted


def test_target_immutability_and_lifecycle(seed: Seed, conn: Connection) -> None:
    u = seed.user()
    t = _target(seed, u)
    expect_db_error(
        conn,
        "UPDATE ml_target_definitions SET status='RETIRED', retired_at=now() WHERE id=:t",
        {"t": t},
    )
    conn.execute(
        text("UPDATE ml_target_definitions SET description='edited while draft, fine' WHERE id=:t"),
        {"t": t},
    )
    conn.execute(
        text(
            "UPDATE ml_target_definitions SET status='APPROVED', hour_convention='HOUR_BEGINNING', "
            "approved_by=:u, approved_at=now(), approval_note='Signed by planning dept' WHERE id=:t"
        ),
        {"t": t, "u": u},
    )
    for sql in (
        'UPDATE ml_target_definitions SET spec=CAST(\'{"type": "COLUMN", "column": "loadshed_mw"}\' AS jsonb) WHERE id=:t',
        "UPDATE ml_target_definitions SET feeder_aggregation='MAX' WHERE id=:t",
        "UPDATE ml_target_definitions SET hour_convention='HOUR_ENDING' WHERE id=:t",
        "UPDATE ml_target_definitions SET approval_note='rewritten history here' WHERE id=:t",
        "UPDATE ml_target_definitions SET status='DRAFT' WHERE id=:t",
        "DELETE FROM ml_target_definitions WHERE id=:t",
    ):
        expect_db_error(conn, sql, {"t": t})
    conn.execute(
        text("UPDATE ml_target_definitions SET status='RETIRED', retired_at=now() WHERE id=:t"),
        {"t": t},
    )
    expect_db_error(
        conn,
        "UPDATE ml_target_definitions SET status='APPROVED', retired_at=NULL WHERE id=:t",
        {"t": t},
    )
    expect_db_error(conn, "DELETE FROM ml_target_definitions WHERE id=:t", {"t": t})


def test_target_draft_can_be_deleted_and_values_validated(seed: Seed, conn: Connection) -> None:
    u = seed.user()
    t = _target(seed, u)
    conn.execute(text("DELETE FROM ml_target_definitions WHERE id=:t"), {"t": t})
    expect_db_error(
        conn,
        TARGET_SQL,
        dict(
            v=1,
            spec='{"type": "COLUMN", "column": "demand_mw"}',
            el=["BOGUS"],
            u=u,
            st="DRAFT",
            hc=None,
            ab=None,
            aa=None,
            an=None,
        ),
    )
    expect_db_error(
        conn,
        TARGET_SQL,
        dict(
            v=1,
            spec='{"type": "COLUMN", "column": "demand_mw"}',
            el=[],
            u=u,
            st="DRAFT",
            hc=None,
            ab=None,
            aa=None,
            an=None,
        ),
    )


def test_revisions_get_strictly_ordered_timestamps_within_one_transaction(
    seed: Seed, conn: Connection
) -> None:
    z, p, f, u = base(seed)
    a = seed.assignment(f, p, "2026-01-01")
    e = seed.entry(a, f, p, u)
    conn.execute(
        text("UPDATE hourly_power_entries SET received_from_grid_mw=1 WHERE id=:e"), {"e": e}
    )
    conn.execute(
        text("UPDATE hourly_power_entries SET received_from_grid_mw=2 WHERE id=:e"), {"e": e}
    )
    times = [
        r[0]
        for r in conn.execute(
            text(
                "SELECT recorded_at FROM hourly_power_entry_revisions "
                "WHERE entry_id=:e ORDER BY revision_no"
            ),
            {"e": e},
        )
    ]
    assert times == sorted(times) and len(set(times)) == 3
