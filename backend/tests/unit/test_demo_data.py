"""The synthetic demo dataset: structure, business rules and the safety guard (all pure)."""

from collections import Counter
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core.password_policy import password_problems
from scripts import demo_data as d

TODAY = date(2026, 10, 28)


def _rows(days: int = 70, seed: int = 20260101):
    plan = d.build_plan(TODAY, days)
    return plan, list(d.iter_entries(plan, seed))


# ------------------------------------------------------------------ safety guard


def test_guard_allows_only_explicit_development_on_a_local_host():
    ok = {"APP_ENV": "development"}
    assert d.check_environment(ok, "postgresql+psycopg://u:p@localhost:5432/x") == []
    assert d.check_environment(ok, "postgresql+psycopg://u:p@127.0.0.1/x") == []
    assert d.check_environment(ok, "postgresql+psycopg://u:p@db:5432/x") == []
    assert d.check_environment(ok, "postgresql+psycopg://u:p@LOCALHOST/x") == []


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"APP_ENV": "test"},
        {"APP_ENV": "production"},
        {"APP_ENV": "Development"},
        {"APP_ENV": ""},
    ],
)
def test_guard_refuses_anything_but_an_explicit_development(env):
    problems = d.check_environment(env, "postgresql+psycopg://u:p@localhost/x")
    assert len(problems) == 1
    assert "APP_ENV" in problems[0]


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg://u:p@prod-db.example.com:5432/x",
        "postgresql+psycopg://u:p@10.0.0.5/x",
        "postgresql+psycopg://u:p@localhost.evil.example/x",
        "not a url",
        "",
    ],
)
def test_guard_refuses_a_non_local_or_unreadable_database_host(url):
    problems = d.check_environment({"APP_ENV": "development"}, url)
    assert len(problems) == 1
    assert "host" in problems[0]


def test_guard_reports_both_problems_and_never_echoes_the_password():
    problems = d.check_environment({}, "postgresql+psycopg://user:s3cretpw@remote.example.com/x")
    assert len(problems) == 2
    assert all("s3cretpw" not in p for p in problems)


# --------------------------------------------------------------- plan structure and business rules


def test_everything_is_clearly_labelled_demo_and_emails_are_reserved():
    plan = d.build_plan(TODAY)
    for z in plan.zones:
        assert z.code.startswith("DEMO-") and z.name.startswith("DEMO")
    for p in plan.pbs:
        assert p.code.startswith("DEMO-") and p.name.startswith("DEMO")
    for g in plan.grids:
        assert g.code.startswith("DEMO-") and g.name.startswith("DEMO")
    assert all(u.email.endswith("@demo.invalid") for u in plan.users)
    assert len({u.email for u in plan.users}) == len(plan.users)


def test_every_pbs_has_a_zone_and_every_feeder_a_grid():
    plan = d.build_plan(TODAY)
    zones = {z.key for z in plan.zones}
    grids = {g.key for g in plan.grids}
    assert all(p.zone_key in zones for p in plan.pbs)
    assert all(f.grid_key in grids for f in plan.feeders)
    codes = Counter((f.grid_key, f.code) for f in plan.feeders)
    assert max(codes.values()) == 1  # feeder codes are unique within a grid


def test_one_grid_serves_pbs_in_two_zones_and_is_attached_to_neither():
    plan = d.build_plan(TODAY)
    zone_of = {p.key: p.zone_key for p in plan.pbs}
    grid_of = {f.key: f.grid_key for f in plan.feeders}
    zones_by_grid: dict[str, set[str]] = {}
    for a in plan.assignments:
        zones_by_grid.setdefault(grid_of[a.feeder_key], set()).add(zone_of[a.pbs_key])
    assert len(zones_by_grid["G1"]) == 2
    assert not hasattr(plan.grids[0], "zone_key") and not hasattr(plan.grids[0], "pbs_key")


def test_assignments_never_overlap_and_the_reassignment_is_adjacent_with_inclusive_bounds():
    plan = d.build_plan(TODAY)
    by_feeder: dict[str, list[d.AssignmentSpec]] = {}
    for a in plan.assignments:
        assert a.effective_to is None or a.effective_to >= a.effective_from
        by_feeder.setdefault(a.feeder_key, []).append(a)
    for items in by_feeder.values():
        items.sort(key=lambda a: a.effective_from)
        for earlier, later in zip(items, items[1:], strict=False):
            assert earlier.effective_to is not None
            assert earlier.effective_to < later.effective_from  # no overlap
    g1f4 = by_feeder["G1F4"]
    assert len(g1f4) == 2
    assert g1f4[0].effective_to + timedelta(days=1) == g1f4[1].effective_from
    assert g1f4[1].effective_to is None
    assert g1f4[0].pbs_key != g1f4[1].pbs_key


def test_assignment_lookup_uses_the_date_not_the_current_assignment():
    plan = d.build_plan(TODAY)
    old, new = [a for a in plan.assignments if a.feeder_key == "G1F4"]
    assert d.assignment_for(plan, "G1F4", old.effective_to) == old
    assert d.assignment_for(plan, "G1F4", new.effective_from) == new
    assert d.assignment_for(plan, "G1F4", plan.start - timedelta(days=1)) is None
    assert d.assignment_for(plan, "NOPE", plan.start) is None


def test_users_cover_every_role_and_pbs_scoped_roles_have_a_pbs():
    plan = d.build_plan(TODAY)
    roles = {u.role for u in plan.users}
    assert roles == {"SUPER_ADMIN", "PBS_ADMIN", "PBS_OPERATOR", "PBS_REPORT_VIEWER"}
    for u in plan.users:
        assert (u.pbs_key is None) == (u.role == "SUPER_ADMIN")
    for p in plan.pbs:  # the entry workflow needs an operator and an approver
        roles = {u.role for u in plan.users if u.pbs_key == p.key}
        assert {"PBS_ADMIN", "PBS_OPERATOR"} <= roles


def test_rejects_unreasonable_history_lengths():
    for days in (0, 6, 401):
        with pytest.raises(ValueError):
            d.build_plan(TODAY, days)


# ------------------------------------------------------------------ entries


def test_entries_respect_the_grain_the_hour_range_and_the_assignment_dates():
    plan, rows = _rows()
    assert len(rows) > 9000
    keys = [(r.assignment_key, r.entry_date, r.entry_hour) for r in rows]
    assert len(keys) == len(set(keys))  # unique per assignment + date + hour
    assignments = {a.key: a for a in plan.assignments}
    for r in rows:
        a = assignments[r.assignment_key]
        assert 0 <= r.entry_hour <= 23
        assert a.feeder_key == r.feeder_key and a.pbs_key == r.pbs_key
        assert a.effective_from <= r.entry_date
        assert a.effective_to is None or r.entry_date <= a.effective_to
        assert r.entry_date < TODAY  # nothing for today or the future


def test_the_reassigned_feeder_switches_pbs_exactly_at_the_boundary():
    plan, rows = _rows()
    old, new = [a for a in plan.assignments if a.feeder_key == "G1F4"]
    mine = [r for r in rows if r.feeder_key == "G1F4"]
    assert {r.pbs_key for r in mine if r.entry_date <= old.effective_to} == {old.pbs_key}
    assert {r.pbs_key for r in mine if r.entry_date >= new.effective_from} == {new.pbs_key}
    assert any(r.entry_date == old.effective_to for r in mine)
    assert any(r.entry_date == new.effective_from for r in mine)


def test_values_are_non_negative_three_decimal_and_never_a_float():
    _, rows = _rows()
    for r in rows:
        for v in (r.received_from_grid_mw, r.local_generation_mw, r.loadshed_mw, r.demand_mw):
            assert isinstance(v, Decimal)
            assert v >= 0
            assert v == v.quantize(Decimal("0.001"))
    assert max(r.demand_mw for r in rows) < Decimal("50")  # fits NUMERIC(12,3) with margin


def test_no_demand_identity_is_built_in():
    # The business has not defined demand, so the demo must not teach the system that
    # demand = received + local + loadshed.
    _, rows = _rows()
    equal = sum(
        1
        for r in rows
        if r.demand_mw == r.received_from_grid_mw + r.local_generation_mw + r.loadshed_mw
    )
    assert equal / len(rows) < 0.05
    sums = [r.received_from_grid_mw + r.local_generation_mw + r.loadshed_mw for r in rows]
    assert any(abs(s - r.demand_mw) > Decimal("0.2") for s, r in zip(sums, rows, strict=True))


def test_gaps_exist_on_purpose_but_are_rare_and_one_feeder_day_is_missing_entirely():
    plan, rows = _rows()
    ((feeder, day),) = plan.missing_feeder_days
    assert not any(r.feeder_key == feeder and r.entry_date == day for r in rows)
    per_feeder_day = Counter((r.feeder_key, r.entry_date) for r in rows)
    possible = sum(
        1
        for off in range(plan.days)
        for f in plan.feeders
        if d.assignment_for(plan, f.key, plan.start + timedelta(days=off))
        and (f.key, plan.start + timedelta(days=off)) not in plan.missing_feeder_days
    )
    missing_hours = possible * 24 - len(rows)
    assert 0 < missing_hours < 0.05 * possible * 24
    assert max(per_feeder_day.values()) == 24


def test_statuses_follow_the_age_of_the_day():
    plan, rows = _rows()
    by_age: dict[int, set[str]] = {}
    for r in rows:
        by_age.setdefault((TODAY - r.entry_date).days, set()).add(r.status)
    assert by_age[1] == {"DRAFT"}
    assert by_age[2] == {"SUBMITTED"}
    assert by_age[10] == {"APPROVED"}
    assert by_age[70] == {"LOCKED"}
    assert d.status_for_age(60) == "APPROVED" and d.status_for_age(61) == "LOCKED"
    # enough eligible history for the pipeline: approved or locked days dominate
    eligible = [r for r in rows if r.status in ("APPROVED", "CORRECTED", "LOCKED")]
    assert len(eligible) > 0.9 * len(rows)


def test_deterministic_for_a_seed_and_different_for_another():
    _, a = _rows(seed=7)
    _, b = _rows(seed=7)
    _, c = _rows(seed=8)
    assert a == b
    assert a != c


def test_demand_has_a_daily_shape_so_the_series_is_not_noise():
    _, rows = _rows()
    f1 = [r for r in rows if r.feeder_key == "G1F1" and r.status == "APPROVED"]
    by_hour = {h: [float(r.demand_mw) for r in f1 if r.entry_hour == h] for h in (3, 19)}
    assert sum(by_hour[19]) / len(by_hour[19]) > 1.3 * (sum(by_hour[3]) / len(by_hour[3]))


# ------------------------------------------------------------------ passwords and geography


def test_generated_passwords_satisfy_the_policy_and_differ():
    plan = d.build_plan(TODAY)
    passwords = [d.generate_password() for _ in plan.users]
    assert len(set(passwords)) == len(passwords)
    for pw, user in zip(passwords, plan.users, strict=True):
        assert password_problems(pw, user.email) == []


def test_placeholder_geography_is_valid_and_marked_opt_in():
    plan = d.build_plan(TODAY)
    keys = {("PBS", p.key) for p in plan.pbs} | {("GRID", g.key) for g in plan.grids}
    assert {(g.kind, g.key) for g in plan.geography} == keys
    for g in plan.geography:
        assert -180 <= g.lon <= 180 and -90 <= g.lat <= 90
        if g.polygon_wkt:
            assert g.polygon_wkt.startswith("MULTIPOLYGON(((") and g.polygon_wkt.endswith(")))")
            pts = g.polygon_wkt[len("MULTIPOLYGON(((") : -3].split(", ")
            assert pts[0] == pts[-1] and len(pts) >= 4  # closed ring
