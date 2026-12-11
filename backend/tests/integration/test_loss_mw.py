"""C10 system loss against a real PostgreSQL. Run on a THROWAWAY database (the history test migrates down and up)."""

import pytest
from alembic import command
from sqlalchemy import Connection, create_engine, text

from tests.integration.conftest import URL, Seed, alembic_config, expect_db_error

_INSERT = (
    "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, "
    "received_from_grid_mw, entered_by{extra_cols}) VALUES (:a, :f, :p, '2026-01-05', :h, 10, :u{extra_vals}) RETURNING id"
)


def _world(seed: Seed) -> tuple[int, int, int, int]:
    z = seed.zone()
    p = seed.pbs(z)
    f = seed.feeder(seed.grid())
    a = seed.assignment(f, p, "2025-01-01")
    return a, f, p, seed.user()


def _entry(seed: Seed, w: tuple[int, int, int, int], hour: int = 0, **cols: object) -> int:
    names = "".join(f", {k}" for k in cols)
    vals = "".join(f", :{k}" for k in cols)
    return seed.one(
        _INSERT.format(extra_cols=names, extra_vals=vals),
        a=w[0],
        f=w[1],
        p=w[2],
        u=w[3],
        h=hour,
        **cols,
    )


def test_new_entry_without_loss_defaults_to_zero(conn: Connection) -> None:
    seed = Seed(conn)
    eid = _entry(seed, _world(seed))
    assert (
        conn.execute(
            text("SELECT loss_mw FROM hourly_power_entries WHERE id=:i"), {"i": eid}
        ).scalar_one()
        == 0
    )
    rev = conn.execute(
        text("SELECT loss_mw FROM hourly_power_entry_revisions WHERE entry_id=:i"), {"i": eid}
    ).scalar_one()
    assert rev == 0


def test_positive_and_explicit_null_loss_are_stored_as_given(conn: Connection) -> None:
    seed = Seed(conn)
    w = _world(seed)
    pos = _entry(seed, w, hour=1, loss_mw="2.345")
    unk = _entry(seed, w, hour=2, loss_mw=None)
    q = text("SELECT loss_mw FROM hourly_power_entries WHERE id=:i")
    assert str(conn.execute(q, {"i": pos}).scalar_one()) == "2.345"
    assert conn.execute(q, {"i": unk}).scalar_one() is None


def test_negative_loss_is_rejected(conn: Connection) -> None:
    seed = Seed(conn)
    w = _world(seed)
    msg = expect_db_error(
        conn,
        _INSERT.format(extra_cols=", loss_mw", extra_vals=", -0.001"),
        {"a": w[0], "f": w[1], "p": w[2], "u": w[3], "h": 3},
    )
    assert "ck_entry_loss_nonneg" in msg


def test_loss_change_in_draft_writes_a_revision(conn: Connection) -> None:
    seed = Seed(conn)
    eid = _entry(seed, _world(seed))
    conn.execute(text("UPDATE hourly_power_entries SET loss_mw = 4 WHERE id=:i"), {"i": eid})
    rows = conn.execute(
        text(
            "SELECT revision_no, loss_mw FROM hourly_power_entry_revisions "
            "WHERE entry_id=:i ORDER BY revision_no"
        ),
        {"i": eid},
    ).all()
    assert [(r[0], int(r[1])) for r in rows] == [(1, 0), (2, 4)]


def test_loss_cannot_change_on_an_approved_entry_without_a_correction(conn: Connection) -> None:
    seed = Seed(conn)
    eid = _entry(seed, _world(seed), status="DRAFT")
    conn.execute(text("UPDATE hourly_power_entries SET status='SUBMITTED' WHERE id=:i"), {"i": eid})
    conn.execute(text("UPDATE hourly_power_entries SET status='APPROVED' WHERE id=:i"), {"i": eid})
    msg = expect_db_error(
        conn, "UPDATE hourly_power_entries SET loss_mw = 9 WHERE id=:i", {"i": eid}
    )
    assert "values can only change" in msg
    conn.execute(
        text("UPDATE hourly_power_entries SET loss_mw = 9, status='CORRECTED' WHERE id=:i"),
        {"i": eid},
    )


def test_existing_rows_keep_unknown_loss_after_the_migration(migrated: None) -> None:
    """Historical rows and revisions must be NULL (unknown), not rewritten to 0, and must stay readable."""
    cfg = alembic_config()
    command.downgrade(cfg, "0017")
    engine = create_engine(URL)  # type: ignore[arg-type]
    try:
        with engine.begin() as c:
            seed = Seed(c)
            z, g = seed.zone(), seed.grid()
            p, f, u = seed.pbs(z), seed.feeder(g), seed.user()
            a = seed.assignment(f, p, "2025-01-01")
            # real history: every account has exactly one role (0039 refuses to upgrade over anything else)
            c.execute(
                text(
                    "INSERT INTO user_roles (user_id, role_id) SELECT :u, id FROM roles WHERE name = 'SUPER_ADMIN'"
                ),
                {"u": u},
            )
            c.execute(
                text(
                    "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, "
                    "received_from_grid_mw, entered_by) VALUES (:a,:f,:p,'2026-01-05',0,10,:u)"
                ),
                {"a": a, "f": f, "p": p, "u": u},
            )
        command.upgrade(cfg, "head")
        with engine.connect() as c:
            assert c.execute(text("SELECT count(*) FROM hourly_power_entries")).scalar_one() == 1
            assert c.execute(text("SELECT loss_mw FROM hourly_power_entries")).scalar_one() is None
            assert (
                c.execute(text("SELECT loss_mw FROM hourly_power_entry_revisions")).scalar_one()
                is None
            )
    finally:
        engine.dispose()
        # Clean database. Works only because every loss_mw is still NULL (0018 downgrade refuses otherwise).
        command.downgrade(cfg, "base")
        command.upgrade(cfg, "head")
