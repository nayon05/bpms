"""Orchestration of the demo seed against a FAKE gateway (SQL syntax is not verified here)."""

import contextlib
import io
import json
import re
from datetime import UTC, date, datetime

import pytest

from app.ml.target import OFFICIAL_DEMAND_SPEC
from scripts import demo_data as demo
from scripts import seed_demo as seed

TODAY = date(2026, 10, 28)
NOW = datetime(2026, 10, 28, 12, 0, tzinfo=UTC)


class FakeDb:
    """Records every statement; hands out globally unique ids (so an id mix-up shows)."""

    def __init__(self, roles=seed.REQUIRED_ROLES, existing_zone=False, existing_user=False):
        self.roles = list(roles)
        self.existing_zone, self.existing_user = existing_zone, existing_user
        self.calls: list[tuple[str, object]] = []
        self.inserted: dict[str, list[tuple[int, dict]]] = {}
        self._next = 1000

    def __call__(self, sql, params=None):
        self.calls.append((sql, params))
        if sql.startswith("SELECT name FROM roles"):
            return [(r,) for r in self.roles]
        if sql.startswith("SELECT code FROM zones"):
            return [("DEMO-Z1",)] if self.existing_zone else []
        if sql.startswith("SELECT email FROM users"):
            return [("demo.admin@demo.invalid",)] if self.existing_user else []
        if "RETURNING id" in sql:
            self._next += 1
            table = re.match(r"INSERT INTO (\w+)", sql).group(1)
            self.inserted.setdefault(table, []).append((self._next, params))
            return [(self._next,)]
        return []

    def statements(self, prefix):
        return [(s, p) for s, p in self.calls if s.startswith(prefix)]


def _run(db=None, plan=None, **opts):
    db = db or FakeDb()
    plan = plan or demo.build_plan(TODAY)
    audits: list[tuple[int, dict]] = []
    result = seed.seed_database(
        db,
        plan,
        seed.SeedOptions(**opts),
        hash_password=lambda pw: f"HASHED<{len(pw)}>",
        now=NOW,
        write_audit=lambda actor, details: audits.append((actor, details)),
    )
    return db, plan, result, audits


def _entry_rows(db):
    return [row for s, p in db.statements("INSERT INTO hourly_power_entries") for row in p]


# ------------------------------------------------------------------ refusal paths write nothing


def test_refuses_when_roles_are_missing_and_writes_nothing():
    db = FakeDb(roles=["SUPER_ADMIN"])
    with pytest.raises(seed.SeedRefused):
        _run(db)
    assert not any(s.startswith(("INSERT", "UPDATE", "DELETE")) for s, _ in db.calls)


@pytest.mark.parametrize("kwargs", [{"existing_zone": True}, {"existing_user": True}])
def test_refuses_when_demo_data_already_exists_and_writes_nothing(kwargs):
    db = FakeDb(**kwargs)
    with pytest.raises(seed.SeedRefused):
        _run(db)
    assert not any(s.startswith(("INSERT", "UPDATE", "DELETE")) for s, _ in db.calls)


# ------------------------------------------------------------------ what is written


def test_counts_match_the_plan_and_every_entry_is_inserted_once():
    db, plan, result, _ = _run()
    rows = _entry_rows(db)
    assert result.counts["entries"] == len(rows) == len(list(demo.iter_entries(plan)))
    assert result.counts["feeders"] == len(plan.feeders) == len(db.inserted["feeders"])
    assert len(db.inserted["zones"]) == 2 and len(db.inserted["pbs"]) == 3
    assert len(db.inserted["grids"]) == 2
    assert len(db.inserted["feeder_pbs_assignments"]) == len(plan.assignments)
    keys = [(r["assignment_id"], r["entry_date"], r["entry_hour"]) for r in rows]
    assert len(keys) == len(set(keys))


def test_inserts_only_never_deletes_and_default_run_updates_nothing():
    db, *_ = _run()
    sql = " ".join(s for s, _ in db.calls).upper()
    for forbidden in ("DELETE", "TRUNCATE", "DROP ", "ALTER "):
        assert forbidden not in sql
    assert not db.statements("UPDATE")


def test_values_are_always_bound_never_interpolated_into_sql():
    db, plan, *_ = _run(with_geography=True, approve_target=True)
    sql = "\n".join(s for s, _ in db.calls)
    tokens = [z.code for z in plan.zones] + [p.code for p in plan.pbs]
    tokens += [u.email for u in plan.users] + ["90.4", "23.8", "Demo District"]
    for token in tokens:
        assert token not in sql, token


def test_executemany_batches_are_bounded_and_complete():
    db, *_ = _run()
    batches = [p for _, p in db.statements("INSERT INTO hourly_power_entries")]
    assert all(isinstance(b, list) and 0 < len(b) <= seed.CHUNK for b in batches)
    assert len(batches) > 1


def test_foreign_keys_line_up_with_the_assignments_that_were_inserted():
    db, plan, *_ = _run()
    triples = {(i, p["feeder_id"], p["pbs_id"]) for i, p in db.inserted["feeder_pbs_assignments"]}
    feeder_ids = {i for i, _ in db.inserted["feeders"]}
    pbs_ids = {i for i, _ in db.inserted["pbs"]}
    for r in _entry_rows(db):
        assert (r["assignment_id"], r["feeder_id"], r["pbs_id"]) in triples
        assert r["feeder_id"] in feeder_ids and r["pbs_id"] in pbs_ids


def test_feeders_and_pbs_reference_the_right_parents():
    db, plan, *_ = _run()
    zone_ids = {i for i, _ in db.inserted["zones"]}
    grid_ids = {i for i, _ in db.inserted["grids"]}
    assert all(p["zone_id"] in zone_ids for _, p in db.inserted["pbs"])
    assert all(p["grid_id"] in grid_ids for _, p in db.inserted["feeders"])
    by_zone = {p["code"]: p["zone_id"] for _, p in db.inserted["pbs"]}
    assert by_zone["DEMO-P1"] == by_zone["DEMO-P2"] != by_zone["DEMO-P3"]


def test_the_reassigned_feeder_is_inserted_old_before_new_with_adjacent_dates():
    db, *_ = _run()
    rows = [p for _, p in db.inserted["feeder_pbs_assignments"]]
    by_feeder: dict[int, list[dict]] = {}
    for p in rows:
        by_feeder.setdefault(p["feeder_id"], []).append(p)
    two = [v for v in by_feeder.values() if len(v) == 2]
    assert len(two) == 1
    old, new = two[0]
    assert old["effective_to"] is not None and old["effective_from"] < new["effective_from"]
    assert (new["effective_from"] - old["effective_to"]).days == 1 and new["effective_to"] is None


def test_workflow_metadata_is_consistent_with_each_status():
    db, *_ = _run()
    users = {i: p for i, p in db.inserted["users"]}
    roles_by_user = {p["uid"]: p["role"] for _, p in db.statements("INSERT INTO user_roles")}
    seen = set()
    for r in _entry_rows(db):
        seen.add(r["status"])
        assert roles_by_user[r["entered_by"]] == "PBS_OPERATOR"
        assert users[r["entered_by"]]["pbs_id"] == r["pbs_id"]
        if r["status"] == "DRAFT":
            assert r["submitted_by"] is None and r["approved_by"] is None
            assert r["approved_at"] is None
        elif r["status"] == "SUBMITTED":
            assert r["submitted_by"] == r["entered_by"] and r["approved_by"] is None
        else:
            assert roles_by_user[r["approved_by"]] == "PBS_ADMIN"
            assert users[r["approved_by"]]["pbs_id"] == r["pbs_id"]
            assert r["submitted_at"] < r["approved_at"]
        if r["submitted_at"]:
            assert r["submitted_at"].tzinfo is not None
            assert r["submitted_at"].date() > r["entry_date"]
    assert seen == {"DRAFT", "SUBMITTED", "APPROVED", "LOCKED"}


def test_users_roles_and_credentials():
    db, plan, result, _ = _run()
    assert len(result.credentials) == len(plan.users) == len(db.inserted["users"])
    assert len({pw for _, _, pw in result.credentials}) == len(plan.users)
    role_of = {p["uid"]: p["role"] for _, p in db.statements("INSERT INTO user_roles")}
    for uid, params in db.inserted["users"]:
        assert (params["pbs_id"] is None) == (role_of[uid] == "SUPER_ADMIN")
    # a plaintext password must not reach the database layer: only the hash does
    blob = repr(db.calls)
    for _, _, pw in result.credentials:
        assert pw not in blob
    assert all(p["hash"].startswith("HASHED<") for _, p in db.inserted["users"])


def test_the_demo_target_is_a_labelled_draft_by_default():
    db, _, result, _ = _run()
    sql, params = db.statements("INSERT INTO ml_target_definitions")[0]
    assert "'DRAFT'" in sql and params["name"] == "DEMO-synthetic-demand"
    assert "NOT a business-approved" in params["description"]
    # DEM-1: the demo target is the official 4-component LINEAR DERIVED formula, never a demand_mw column
    assert json.loads(params["spec"]) == OFFICIAL_DEMAND_SPEC and params["semantics"] == "DERIVED"
    assert "demand_mw" not in params["spec"]
    assert result.target_id is not None
    assert not db.statements("UPDATE ml_target_definitions")


def test_approving_the_demo_target_is_explicit_labelled_and_guarded_to_drafts():
    db, _, result, _ = _run(approve_target=True)
    ((sql, params),) = db.statements("UPDATE ml_target_definitions")
    assert "status = 'DRAFT'" in sql and "'APPROVED'" in sql and "approval_note" in sql
    assert params["note"].startswith("DEMO ONLY") and params["id"] == result.target_id
    admin_id = next(i for i, p in db.inserted["users"] if p["email"] == "demo.admin@demo.invalid")
    assert params["by"] == admin_id


def test_geography_is_opt_in_and_bound():
    off, *_ = _run()
    assert not off.statements("UPDATE")
    on, *_ = _run(with_geography=True)
    updates = on.statements("UPDATE")
    assert len(updates) == 7  # 5 points + 2 polygons
    assert all("ST_SetSRID" in s for s, _ in updates)
    assert {s.split()[1] for s, _ in updates} == {"pbs", "grids"}


def test_one_audit_row_is_written_by_the_demo_admin_and_says_synthetic():
    db, _, result, audits = _run()
    assert len(audits) == 1
    actor, details = audits[0]
    assert actor == next(i for i, p in db.inserted["users"] if p["email"].startswith("demo.admin@"))
    assert details["synthetic"] is True and details["counts"] == result.counts


def test_a_shorter_history_works_and_scales_the_entries():
    short = demo.build_plan(TODAY, 14)
    db, _, result, _ = _run(plan=short)
    assert 14 * 24 * 5 < result.counts["entries"] < 14 * 24 * 7


# --------------------------------------------------------------- command line (no database)


def test_dry_run_prints_a_summary_and_touches_nothing():
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = seed.main(["--dry-run", "--today", "2026-10-28"])
    assert code == 0
    text = out.getvalue()
    assert "9851 hourly entries" in text or "hourly entries" in text
    assert "nothing was written" in text.lower()


def test_unreasonable_days_exit_with_code_two():
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        assert seed.main(["--dry-run", "--days", "3", "--today", "2026-10-28"]) == 2
    assert "days must be between" in err.getvalue()
