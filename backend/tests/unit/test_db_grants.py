"""The least-privilege role (scripts/db_grants.py): the privilege matrix is tied to the migrations and to the code,
so a new table, a new DELETE, or a widened privilege cannot slip in unnoticed. No database is needed."""
import io
import re
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from scripts import db_grants as g

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "app"


def py_files(base: Path):  # type: ignore[no-untyped-def]
    return [p for p in base.rglob("*.py") if "__pycache__" not in p.parts]


def migration_tables() -> set[str]:
    found: set[str] = set()
    for path in (ROOT / "migrations" / "versions").glob("*.py"):
        found |= set(re.findall(r"CREATE TABLE (?:IF NOT EXISTS )?([a-z_]+)", path.read_text()))
    return found


# --------------------------------------------------------------------- the matrix matches the schema and the code

def test_every_table_the_migrations_create_is_classified_and_nothing_else_is():
    assert migration_tables() == set(g.GRANTS)


def test_every_table_is_at_least_readable_and_nothing_gets_dangerous_privileges():
    for table, privs in g.GRANTS.items():
        assert g.SELECT in privs, table
        assert privs <= {g.SELECT, g.INSERT, g.UPDATE, g.DELETE}, table      # never TRUNCATE / REFERENCES / TRIGGER


ORM_DELETE_SITES = {   # file -> the table that session.delete() removes rows from
    "features/pbs/service.py": "pbs", "features/grids/service.py": "grids", "features/feeders/service.py": "feeders",
    "features/zones/service.py": "zones", "features/network_assignments/service.py": "feeder_pbs_assignments",
    "features/forecasting/service.py": "ml_target_definitions",
    "features/schedules/service.py": "pbs_operational_schedule_assignments",   # only an assignment that has not started yet
    "features/schedules/service_tou.py": "pbs_tou_schedule_assignments",        # same rule
    "features/schedules/service_grace.py": "operational_grace_versions",        # B1: only a grace version that has not taken effect yet
}
# features/users/repository.py: delete(user_roles) before re-inserting a role;
# features/schedules/service_tou.py: delete(B) replaces the bands of a DRAFT TOU version (the guard trigger refuses any other state)
OTHER_DELETE_SITES = {"user_roles", "tou_time_bands"}


def test_every_place_the_code_deletes_rows_is_known_and_has_the_privilege():
    raw: set[str] = set()
    for path in py_files(APP):
        text = path.read_text()
        rel = path.relative_to(APP).as_posix()
        raw |= set(re.findall(r"DELETE FROM ([a-z_]+)", text))
        if re.search(r"\bdb\.delete\(", text):
            assert rel in ORM_DELETE_SITES, f"{rel} deletes rows: classify it in ORM_DELETE_SITES and in GRANTS"
    assert "delete(user_roles)" in (APP / "features/users/repository.py").read_text()
    sites = raw | set(ORM_DELETE_SITES.values()) | OTHER_DELETE_SITES
    for table in sites:
        assert g.DELETE in g.GRANTS[table], f"the code deletes from {table} but the role may not"


def test_delete_is_granted_only_where_the_code_needs_it():
    raw = {t for p in py_files(APP) for t in re.findall(r"DELETE FROM ([a-z_]+)", p.read_text())}
    needed = raw | set(ORM_DELETE_SITES.values()) | OTHER_DELETE_SITES
    granted = {t for t, privs in g.GRANTS.items() if g.DELETE in privs}
    assert granted == needed, f"DELETE granted without a use: {sorted(granted - needed)}"


def test_evidence_tables_can_never_be_deleted_and_the_log_tables_never_changed():
    for table in ("hourly_power_entries", "ml_model_versions", "ml_training_runs", "anomaly_detections", "users"):
        assert g.DELETE not in g.GRANTS[table], table
    assert g.APPEND_ONLY == {"audit_logs", "hourly_power_entry_revisions", "feeder_pbs_assignment_revisions", "tou_holiday_calendar_revisions",
                            "pbs_tou_assignment_history"}
    for table in g.APPEND_ONLY:
        assert g.GRANTS[table] == {g.SELECT, g.INSERT}, table                       # no UPDATE, no DELETE
    assert g.UPDATE not in g.GRANTS["power_forecasts"]                              # inserted once, never edited


def test_row_locking_needs_update_privilege_and_raw_updates_and_upserts_are_covered():
    for table in g.ROW_LOCKED:
        assert g.UPDATE in g.GRANTS[table], f"SELECT ... FOR UPDATE on {table} needs UPDATE"
    raw_updates = {t for p in py_files(APP) for t in re.findall(r"UPDATE ([a-z_]+) SET", p.read_text())}
    for table in raw_updates:
        assert g.UPDATE in g.GRANTS[table], table
    assert {g.INSERT, g.UPDATE} <= g.GRANTS["worker_status"]                         # INSERT ... ON CONFLICT DO UPDATE


def test_the_matrix_changes_only_where_the_tests_above_allow():
    # A readable snapshot: widening any line here is a deliberate, reviewed decision.
    assert g.GRANTS["audit_logs"] == {"SELECT", "INSERT"}
    assert g.GRANTS["hourly_power_entry_revisions"] == {"SELECT", "INSERT"}
    assert g.GRANTS["roles"] == g.GRANTS["permissions"] == g.GRANTS["role_permissions"] == {"SELECT"}
    assert g.GRANTS["power_forecasts"] == {"SELECT", "INSERT", "DELETE"}


def test_the_live_check_looks_at_every_privilege_that_could_hurt():
    # --verify asks the database about exactly these; if one were dropped here, a stray TRUNCATE grant would go unseen.
    assert {"SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"} <= set(g.ALL_TABLE_PRIVS)
    assert {"rolsuper", "rolcreatedb", "rolcreaterole", "rolreplication", "rolbypassrls"} == set(g.ROLE_ATTRIBUTES)


# --------------------------------------------------------------------------------------------- generated SQL

def test_the_generated_sql_resets_then_grants_and_never_uses_broad_forms():
    statements = g.grant_statements()
    revoke = next(i for i, s in enumerate(statements) if s.startswith("REVOKE ALL ON ALL TABLES"))
    assert all(i > revoke for i, s in enumerate(statements) if s.startswith("GRANT SELECT"))
    text = g.render_sql()
    assert "GRANT ALL" not in text and "SUPERUSER" not in text and "PASSWORD" not in text
    assert "ON ALL TABLES IN SCHEMA public TO" not in text                              # only the REVOKE form
    assert text == g.render_sql()                                                       # deterministic
    assert all(re.search(rf"ON {t} TO bpms_app;", text) for t in g.GRANTS)


def test_the_role_is_unprivileged_and_the_password_never_appears_in_the_sql():
    sql = g.role_statement()
    for attr in ("NOSUPERUSER", "NOCREATEDB", "NOCREATEROLE", "NOREPLICATION", "NOBYPASSRLS"):
        assert attr in sql
    assert "current_setting('bpms.app_password')" in sql and "%L" in sql
    assert not re.search(r"PASSWORD\s+'", sql)                                           # no literal password


def test_the_committed_sql_file_is_up_to_date_and_the_check_command_says_so():
    assert g.SQL_FILE.read_text(encoding="utf-8") == g.render_sql()
    out = io.StringIO()
    with redirect_stdout(out):
        assert g.main(["--check"]) == 0
    assert "up to date" in out.getvalue()


def test_a_stale_sql_file_fails_the_check(tmp_path):
    original = g.SQL_FILE
    try:
        g.SQL_FILE = tmp_path / "stale.sql"
        g.SQL_FILE.write_text("-- old\n", encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out):
            assert g.main(["--check"]) == 1
        assert "stale" in out.getvalue()
        g.SQL_FILE = tmp_path / "missing.sql"
        with redirect_stdout(io.StringIO()):
            assert g.main(["--check"]) == 1
    finally:
        g.SQL_FILE = original


def test_database_commands_refuse_to_run_without_an_admin_url():
    import os
    saved = os.environ.pop("DATABASE_ADMIN_URL", None)
    try:
        with redirect_stdout(io.StringIO()):
            assert g.main(["--apply"]) == 2 and g.main(["--verify"]) == 2
    finally:
        if saved is not None:
            os.environ["DATABASE_ADMIN_URL"] = saved


def test_url_conversion():
    assert g.to_conninfo("postgresql+psycopg://u:p@h:5432/d") == "postgresql://u:p@h:5432/d"
    assert g.to_conninfo("postgresql://u@h/d") == "postgresql://u@h/d"
    with pytest.raises(ValueError):
        g.to_conninfo("mysql://u@h/d")


# ------------------------------------------------------------------------------------- comparing with a database

def exact() -> dict[str, set[str]]:
    return {t: set(p) for t, p in g.GRANTS.items()}


def test_an_exact_match_has_no_problems_and_extra_empty_tables_are_fine():
    actual = exact()
    actual["alembic_version"] = set()
    assert g.compare_privileges(g.expected_table_privileges(), actual) == []


def test_a_missing_privilege_is_reported():
    actual = exact()
    actual["zones"].discard("DELETE")
    (problem,) = g.compare_privileges(g.expected_table_privileges(), actual)
    assert "zones" in problem and "missing" in problem and "DELETE" in problem


def test_too_much_privilege_is_reported_especially_on_the_append_only_tables():
    actual = exact()
    actual["audit_logs"] |= {"UPDATE", "DELETE", "TRUNCATE"}
    (problem,) = g.compare_privileges(g.expected_table_privileges(), actual)
    assert "audit_logs" in problem and "too much" in problem and "TRUNCATE" in problem


def test_an_unclassified_table_that_the_role_can_touch_is_reported_but_a_postgis_table_is_not():
    actual = exact()
    actual["new_table"] = {"SELECT"}
    actual["spatial_ref_sys"] = {"SELECT"}
    (problem,) = g.compare_privileges(g.expected_table_privileges(), actual)
    assert "new_table" in problem and "not classified" in problem


def test_a_table_the_matrix_expects_but_the_database_lacks_is_reported():
    actual = exact()
    del actual["power_forecasts"]
    (problem,) = g.compare_privileges(g.expected_table_privileges(), actual)
    assert "power_forecasts" in problem and "migration" in problem
