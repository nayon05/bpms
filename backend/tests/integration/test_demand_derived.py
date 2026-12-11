"""DEM-1 (migration 0037): demand_mw is derived (Gen + Grid + Load Shed + Loss) and read-only; history keeps its entered values,
labelled ENTERED. Real PostgreSQL only (the rule lives in the trigger trg_entries_demand_derive). Decisions DEM-1, DEM-1a, DEM-1b."""

from decimal import Decimal

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import Connection, create_engine, text

from tests.integration.conftest import URL, Seed, alembic_config, expect_db_error
from tests.integration.helpers import headers_for
from tests.integration.test_entries_api import API, DAY, LATE, act, post_entry, world
from tests.integration.test_entry_period_backfill import _purge

FULL = {
    "local_generation_mw": 120,
    "received_from_grid_mw": 80,
    "loadshed_mw": 10,
    "loss_mw": 5,
}  # 215 (CLAUDE.md section 6)
COMPONENTS = tuple(FULL)

_INSERT = (
    "INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, entry_hour, entered_by{names}) "
    "VALUES (:a, :f, :p, '2026-01-05', :h, :u{binds}) RETURNING id"
)


def _world(seed: Seed) -> tuple[int, int, int, int]:
    z = seed.zone()
    p = seed.pbs(z)
    f = seed.feeder(seed.grid())
    return seed.assignment(f, p, "2025-01-01"), f, p, seed.user()


def _insert(seed: Seed, w: tuple[int, int, int, int], hour: int = 0, **cols: object) -> int:
    """A raw insert WITHOUT demand_source: the database default (DERIVED) applies, as for every new row."""
    names = "".join(f", {k}" for k in cols)
    binds = "".join(f", :{k}" for k in cols)
    return seed.one(
        _INSERT.format(names=names, binds=binds), a=w[0], f=w[1], p=w[2], u=w[3], h=hour, **cols
    )


def _row(conn: Connection, eid: int) -> tuple[Decimal | None, str]:
    r = conn.execute(
        text("SELECT demand_mw, demand_source FROM hourly_power_entries WHERE id = :i"), {"i": eid}
    ).one()
    return r[0], r[1]


# ---- the derivation (database) ---------------------------------------------------------------------------------------------
def test_all_four_components_give_the_official_sum(conn: Connection) -> None:
    seed = Seed(conn)
    eid = _insert(seed, _world(seed), **FULL)
    assert _row(conn, eid) == (Decimal("215.000"), "DERIVED")


@pytest.mark.parametrize("missing", COMPONENTS)
def test_one_missing_component_makes_demand_null_never_zero(conn: Connection, missing: str) -> None:
    seed = Seed(conn)
    eid = _insert(
        seed, _world(seed), **{**FULL, missing: None}
    )  # explicit NULL (loss would otherwise default to 0)
    assert _row(conn, eid) == (None, "DERIVED")


def test_several_missing_components_make_demand_null(conn: Connection) -> None:
    seed = Seed(conn)
    eid = _insert(
        seed,
        _world(seed),
        received_from_grid_mw=10,
        local_generation_mw=None,
        loadshed_mw=None,
        loss_mw=None,
    )
    assert _row(conn, eid) == (None, "DERIVED")


def test_omitted_loss_uses_the_approved_default_zero(conn: Connection) -> None:
    """C10: a NEW row without loss stores loss 0 (column default, applied before the trigger), so demand is the other three."""
    seed = Seed(conn)
    eid = _insert(
        seed, _world(seed), local_generation_mw=120, received_from_grid_mw=80, loadshed_mw=10
    )
    assert _row(conn, eid) == (Decimal("210.000"), "DERIVED")


def test_a_written_demand_is_refused_on_a_new_row(conn: Connection) -> None:
    seed = Seed(conn)
    w = _world(seed)
    msg = expect_db_error(
        conn,
        _INSERT.format(names=", received_from_grid_mw, demand_mw", binds=", 10, 12"),
        {"a": w[0], "f": w[1], "p": w[2], "u": w[3], "h": 1},
    )
    assert "demand_mw is derived" in msg


def test_any_component_change_recomputes_and_a_partial_update_leaves_nothing_stale(
    conn: Connection,
) -> None:
    seed = Seed(conn)
    eid = _insert(seed, _world(seed), **FULL)
    upd = "UPDATE hourly_power_entries SET {col} = :v WHERE id = :i"
    expected = dict(FULL)
    for col, value in (
        ("local_generation_mw", 100),
        ("received_from_grid_mw", 70),
        ("loadshed_mw", 0),
        ("loss_mw", 2),
    ):
        conn.execute(
            text(upd.format(col=col)), {"v": value, "i": eid}
        )  # one column at a time: a partial update
        expected[col] = value
        assert _row(conn, eid) == (
            Decimal(sum(expected.values())).quantize(Decimal("0.001")),
            "DERIVED",
        ), col
    conn.execute(text(upd.format(col="loss_mw")), {"v": None, "i": eid})
    assert _row(conn, eid) == (None, "DERIVED")  # a component removed: demand unknown again
    conn.execute(text(upd.format(col="loss_mw")), {"v": 1, "i": eid})
    assert _row(conn, eid) == (Decimal("171.000"), "DERIVED")


def test_demand_and_its_source_are_never_written_directly(conn: Connection) -> None:
    seed = Seed(conn)
    w = _world(seed)
    derived = _insert(seed, w, **FULL)
    entered = seed.entry(
        w[0], w[1], w[2], w[3], date="2026-01-05", hour=2
    )  # history: typed demand 12, ENTERED
    for eid in (derived, entered):
        assert "demand_mw is derived" in expect_db_error(
            conn, "UPDATE hourly_power_entries SET demand_mw = 1 WHERE id = :i", {"i": eid}
        )
    assert "demand_source is maintained" in expect_db_error(
        conn,
        "UPDATE hourly_power_entries SET demand_source = 'DERIVED' WHERE id = :i",
        {"i": entered},
    )
    assert "demand_source is maintained" in expect_db_error(
        conn,
        "UPDATE hourly_power_entries SET demand_source = 'ENTERED' WHERE id = :i",
        {"i": derived},
    )
    assert "ck_entry_demand_source" in expect_db_error(
        conn,
        _INSERT.format(names=", demand_source", binds=", 'TYPED'"),
        {"a": w[0], "f": w[1], "p": w[2], "u": w[3], "h": 3},
    )


# ---- history (ENTERED) -------------------------------------------------------------------------------------------------------
def test_entered_history_is_kept_through_status_changes(conn: Connection) -> None:
    seed = Seed(conn)
    w = _world(seed)
    eid = seed.entry(
        w[0], w[1], w[2], w[3], date="2026-01-05", **FULL
    )  # typed demand 12, although the components say 215
    assert _row(conn, eid) == (Decimal("12.000"), "ENTERED")
    for status in ("SUBMITTED", "APPROVED", "LOCKED"):
        conn.execute(
            text("UPDATE hourly_power_entries SET status = :s WHERE id = :i"),
            {"s": status, "i": eid},
        )
        assert _row(conn, eid) == (Decimal("12.000"), "ENTERED"), status


def test_editing_a_component_of_an_entered_row_switches_it_to_derived_and_keeps_the_typed_value_in_the_revisions(
    conn: Connection,
) -> None:
    """DEM-1a."""
    seed = Seed(conn)
    w = _world(seed)
    eid = seed.entry(w[0], w[1], w[2], w[3], date="2026-01-05", **FULL)
    conn.execute(text("UPDATE hourly_power_entries SET loss_mw = 6 WHERE id = :i"), {"i": eid})
    assert _row(conn, eid) == (Decimal("216.000"), "DERIVED")
    revs = conn.execute(
        text(
            "SELECT revision_no, demand_mw, demand_source FROM hourly_power_entry_revisions "
            "WHERE entry_id = :i ORDER BY revision_no"
        ),
        {"i": eid},
    ).all()
    assert [tuple(r) for r in revs] == [
        (1, Decimal("12.000"), "ENTERED"),
        (2, Decimal("216.000"), "DERIVED"),
    ]
    expect_db_error(
        conn,
        "UPDATE hourly_power_entry_revisions SET demand_source = 'DERIVED' WHERE entry_id = :i",
        {"i": eid},
    )  # the revision log stays append-only


def test_revisions_record_the_source_of_every_write(conn: Connection) -> None:
    seed = Seed(conn)
    eid = _insert(seed, _world(seed), **FULL)
    conn.execute(text("UPDATE hourly_power_entries SET loadshed_mw = 0 WHERE id = :i"), {"i": eid})
    revs = conn.execute(
        text(
            "SELECT demand_mw, demand_source FROM hourly_power_entry_revisions WHERE entry_id = :i "
            "ORDER BY revision_no"
        ),
        {"i": eid},
    ).all()
    assert [tuple(r) for r in revs] == [
        (Decimal("215.000"), "DERIVED"),
        (Decimal("205.000"), "DERIVED"),
    ]


# ---- the API ------------------------------------------------------------------------------------------------------------------
def test_api_create_returns_the_derived_demand(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, _, fa, _ = world(seed)
    h = headers_for(client, conn, seed, "PBS_OPERATOR", "op@example.test", pa)
    full = post_entry(client, h, fa, hour=0, **{k: str(v) for k, v in FULL.items()})
    assert full.status_code == 201, full.text
    assert full.json()["demand_mw"] == "215.000" and full.json()["demand_source"] == "DERIVED"
    partial = post_entry(
        client, h, fa, hour=1, received_from_grid_mw="80", local_generation_mw="120"
    )  # load shed missing
    assert partial.json()["demand_mw"] is None and partial.json()["demand_source"] == "DERIVED"


@pytest.mark.parametrize("demand", ["5", None])
def test_api_refuses_a_client_supplied_demand_everywhere(
    client: TestClient, conn: Connection, seed: Seed, demand: str | None
) -> None:
    pa, _, fa, _ = world(seed)
    op = headers_for(client, conn, seed, "PBS_OPERATOR", "op@example.test", pa)
    ad = headers_for(client, conn, seed, "PBS_ADMIN", "ad@example.test", pa)
    created = post_entry(client, op, fa, demand_mw=demand)
    assert created.status_code == 422 and "derived" in created.text
    e = post_entry(client, op, fa, received_from_grid_mw="10").json()
    upd = client.patch(
        f"{API}/entries/{e['id']}",
        headers=op,
        json={"version": e["version"], "demand_mw": demand, "late_reason": LATE},
    )
    assert upd.status_code == 422 and "derived" in upd.text
    bulk = client.put(
        f"{API}/entries/bulk",
        headers=op,
        json={
            "late_reason": LATE,
            "items": [
                {
                    "feeder_id": fa,
                    "entry_date": DAY,
                    "entry_hour": 5,
                    "received_from_grid_mw": "1",
                    "demand_mw": demand,
                }
            ],
        },
    )
    assert bulk.status_code == 422 and "derived" in bulk.text
    s = act(client, op, e["id"], "SUBMIT", e["version"]).json()
    a = act(client, ad, e["id"], "APPROVE", s["version"]).json()
    cor = act(
        client,
        ad,
        e["id"],
        "CORRECT",
        a["version"],
        reason="meter re-read",
        values={"demand_mw": demand},
    )
    assert cor.status_code == 422 and "derived" in cor.text
    assert (
        conn.execute(
            text("SELECT count(*) FROM hourly_power_entries WHERE pbs_id = :p"), {"p": pa}
        ).scalar_one()
        == 1
    )


def test_api_update_and_bulk_recompute_without_stale_values(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, _, fa, _ = world(seed)
    h = headers_for(client, conn, seed, "PBS_OPERATOR", "op@example.test", pa)
    e = post_entry(client, h, fa, **{k: str(v) for k, v in FULL.items()}).json()
    r = client.patch(
        f"{API}/entries/{e['id']}",
        headers=h,
        json={"version": e["version"], "loss_mw": "15", "late_reason": LATE},
    )
    assert (
        r.status_code == 200 and r.json()["demand_mw"] == "225.000"
    )  # partial update: only loss sent
    r2 = client.patch(
        f"{API}/entries/{e['id']}",
        headers=h,
        json={"version": r.json()["version"], "loadshed_mw": None, "late_reason": LATE},
    )
    assert r2.json()["demand_mw"] is None  # a component cleared: no stale 225
    bulk = client.put(
        f"{API}/entries/bulk",
        headers=h,
        json={
            "late_reason": LATE,
            "items": [
                {
                    "feeder_id": fa,
                    "entry_date": DAY,
                    "entry_hour": 0,
                    "loadshed_mw": "10",
                    "version": r2.json()["version"],
                }
            ],
        },
    )
    assert bulk.status_code == 200 and bulk.json()["updated"] == 1, bulk.text
    got = client.get(f"{API}/entries/{e['id']}", headers=h).json()
    assert got["demand_mw"] == "225.000" and got["demand_source"] == "DERIVED"


def test_api_correction_of_history_switches_to_derived_and_the_revisions_keep_the_entered_value(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    pa, _, fa, _ = world(seed)
    ad = headers_for(client, conn, seed, "PBS_ADMIN", "ad@example.test", pa)
    a = conn.execute(
        text("SELECT id FROM feeder_pbs_assignments WHERE feeder_id = :f"), {"f": fa}
    ).scalar_one()
    eid = seed.entry(
        a, fa, pa, seed.user(), date=DAY, hour=7, status="APPROVED", **FULL
    )  # history: typed demand 12
    before = client.get(f"{API}/entries/{eid}", headers=ad).json()
    assert (
        before["demand_mw"] == "12.000" and before["demand_source"] == "ENTERED"
    )  # history unchanged and labelled
    c = act(
        client,
        ad,
        eid,
        "CORRECT",
        before["version"],
        reason="meter re-read",
        values={"loadshed_mw": "20"},
    )
    assert c.status_code == 200, c.text
    assert c.json()["demand_mw"] == "225.000" and c.json()["demand_source"] == "DERIVED"
    revs = client.get(f"{API}/entries/{eid}/revisions", headers=ad).json()
    assert (revs[0]["demand_mw"], revs[0]["demand_source"]) == ("12.000", "ENTERED")
    assert (revs[-1]["demand_mw"], revs[-1]["demand_source"]) == ("225.000", "DERIVED")


def test_reports_count_entered_demand_only_for_entered_rows(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    """DEM-1b: an hour of history shows its entered demand; an hour of derived data shows none, and official demand covers it."""
    pa, _, fa, _ = world(seed)
    su = headers_for(client, conn, seed, "SUPER_ADMIN", "su@example.test")
    a = conn.execute(
        text("SELECT id FROM feeder_pbs_assignments WHERE feeder_id = :f"), {"f": fa}
    ).scalar_one()
    u = seed.user()
    seed.entry(
        a, fa, pa, u, date="2026-01-05", hour=0, status="APPROVED", **FULL
    )  # ENTERED, typed demand 12
    _insert(seed, (a, fa, pa, u), hour=1, **FULL)  # DERIVED (215)
    conn.execute(
        text(
            "UPDATE hourly_power_entries SET status = 'SUBMITTED' WHERE entry_hour = 1 AND feeder_id = :f"
        ),
        {"f": fa},
    )
    conn.execute(
        text(
            "UPDATE hourly_power_entries SET status = 'APPROVED' WHERE entry_hour = 1 AND feeder_id = :f"
        ),
        {"f": fa},
    )
    rows = client.get(
        f"{API}/reports/pbs?date_from=2026-01-05&date_to=2026-01-05&grain=HOURLY", headers=su
    ).json()["items"]
    by_hour = {r["entry_hour"]: r for r in rows}
    assert (
        Decimal(by_hour[0]["entered_demand_mw"]) == 12
        and Decimal(by_hour[0]["official_demand_mw"]) == 215
    )
    assert (
        by_hour[1]["entered_demand_mw"] is None and Decimal(by_hour[1]["official_demand_mw"]) == 215
    )


# ---- the migration ------------------------------------------------------------------------------------------------------------
def test_migration_labels_history_entered_without_rewriting_it(migrated: None) -> None:
    cfg = alembic_config()
    command.downgrade(cfg, "0036")
    engine = create_engine(URL)  # type: ignore[arg-type]
    cols = (
        "received_from_grid_mw, local_generation_mw, loadshed_mw, demand_mw, loss_mw, status, version, updated_at, "
        "created_at, period_start_at"
    )
    try:
        with engine.connect() as c:
            assert c.execute(text("SELECT count(*) FROM hourly_power_entries")).scalar_one() == 0, (
                "needs an empty test database"
            )
        with engine.begin() as c:
            seed = Seed(c)
            w = _world(seed)
            typed = _insert(
                seed, w, hour=0, demand_mw=12, **FULL
            )  # typed demand that disagrees with the formula
            no_demand = _insert(
                seed, w, hour=1, received_from_grid_mw=10
            )  # history without any demand
            before = {
                r[0]: tuple(r[1:])
                for r in c.execute(text(f"SELECT id, {cols} FROM hourly_power_entries"))  # noqa: S608 - test-owned constant SQL fragments, no outside input
            }
            revisions_before = c.execute(
                text("SELECT count(*) FROM hourly_power_entry_revisions")
            ).scalar_one()

        command.upgrade(cfg, "0037")
        with engine.connect() as c:
            after = {
                r[0]: tuple(r[1:])
                for r in c.execute(text(f"SELECT id, {cols} FROM hourly_power_entries"))  # noqa: S608 - test-owned constant SQL fragments, no outside input
            }
            assert after == before  # nothing rewritten, updated_at included
            src = dict(c.execute(text("SELECT id, demand_source FROM hourly_power_entries")).all())
            assert src == {typed: "ENTERED", no_demand: "ENTERED"}
            assert (
                c.execute(text("SELECT count(*) FROM hourly_power_entry_revisions")).scalar_one()
                == revisions_before
            )
            assert {
                r[0]
                for r in c.execute(
                    text("SELECT DISTINCT demand_source FROM hourly_power_entry_revisions")
                )
            } == {"ENTERED"}
            assert (
                c.execute(
                    text(
                        "SELECT column_default FROM information_schema.columns WHERE table_name = "
                        "'hourly_power_entries' AND column_name = 'demand_source'"
                    )
                ).scalar_one()
                == "'DERIVED'::character varying"
            )

        command.downgrade(cfg, "0036")  # allowed: nothing is DERIVED yet
        with engine.connect() as c:
            undone = {
                r[0]: tuple(r[1:])
                for r in c.execute(text(f"SELECT id, {cols} FROM hourly_power_entries"))  # noqa: S608 - test-owned constant SQL fragments, no outside input
            }
        assert undone == before
        command.upgrade(cfg, "0037")
        with engine.begin() as c:
            _insert(Seed(c), w, hour=2, **FULL)  # a DERIVED row now exists
        with pytest.raises(RuntimeError, match="server-derived demand"):
            command.downgrade(cfg, "0036")
    finally:
        _purge(engine)  # first: 0039 refuses to upgrade over this test's role-less seed user
        command.upgrade(cfg, "head")
        engine.dispose()
