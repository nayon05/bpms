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
        assert privs <= {g.SELECT, g.INSERT, g.UPDATE, g.DELETE}, (
            table
        )  # never TRUNCATE / REFERENCES / TRIGGER


ORM_DELETE_SITES = {  # file -> the table that session.delete() removes rows from
    "features/pbs/service.py": "pbs",
    "features/grids/service.py": "grids",
    "features/feeders/service.py": "feeders",
    "features/zones/service.py": "zones",
    "features/network_assignments/service.py": "feeder_pbs_assignments",
    "features/forecasting/service.py": "ml_target_definitions",
    "features/schedules/service.py": "pbs_operational_schedule_assignments",  # only an assignment that has not started yet
    "features/schedules/service_tou.py": "pbs_tou_schedule_assignments",  # same rule
    "features/schedules/service_grace.py": "operational_grace_versions",  # B1: only a grace version that has not taken effect yet
    "features/anomalies/service_flat_run.py": "anomaly_flat_run_versions",  # U-8: only a threshold version that has not taken effect yet
    "features/eligibility/service.py": "entry_eligibility_policy_versions",  # D-02: only a policy version that has not taken effect yet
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
            assert rel in ORM_DELETE_SITES, (
                f"{rel} deletes rows: classify it in ORM_DELETE_SITES and in GRANTS"
            )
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
    for table in (
        "hourly_power_entries",
        "ml_model_versions",
        "ml_training_runs",
        "anomaly_detections",
        "users",
    ):
        assert g.DELETE not in g.GRANTS[table], table
    assert g.APPEND_ONLY == {
        "audit_logs",
        "hourly_power_entry_revisions",
        "feeder_pbs_assignment_revisions",
        "tou_holiday_calendar_revisions",
        "pbs_tou_assignment_history",
    }
    for table in g.APPEND_ONLY:
        assert g.GRANTS[table] == {g.SELECT, g.INSERT}, table  # no UPDATE, no DELETE
    assert g.UPDATE not in g.GRANTS["power_forecasts"]  # inserted once, never edited


def test_row_locking_needs_update_privilege_and_raw_updates_and_upserts_are_covered():
    for table in g.ROW_LOCKED:
        assert g.UPDATE in g.GRANTS[table], f"SELECT ... FOR UPDATE on {table} needs UPDATE"
    raw_updates = {
        t for p in py_files(APP) for t in re.findall(r"UPDATE ([a-z_]+) SET", p.read_text())
    }
    for table in raw_updates:
        assert g.UPDATE in g.GRANTS[table], table
    assert {g.INSERT, g.UPDATE} <= g.GRANTS["worker_status"]  # INSERT ... ON CONFLICT DO UPDATE


def test_the_matrix_changes_only_where_the_tests_above_allow():
    # A readable snapshot: widening any line here is a deliberate, reviewed decision.
    assert g.GRANTS["audit_logs"] == {"SELECT", "INSERT"}
    assert g.GRANTS["hourly_power_entry_revisions"] == {"SELECT", "INSERT"}
    assert (
        g.GRANTS["roles"] == g.GRANTS["permissions"] == g.GRANTS["role_permissions"] == {"SELECT"}
    )
    assert g.GRANTS["power_forecasts"] == {"SELECT", "INSERT", "DELETE"}


def test_the_live_check_looks_at_every_privilege_that_could_hurt():
    # --verify asks the database about exactly these; if one were dropped here, a stray TRUNCATE grant would go unseen.
    assert {"SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER"} <= set(
        g.ALL_TABLE_PRIVS
    )
    assert {
        "rolsuper",
        "rolcreatedb",
        "rolcreaterole",
        "rolreplication",
        "rolbypassrls",
        "rolinherit",
    } == set(g.ROLE_ATTRIBUTES)
    assert (
        all(g.ROLE_TARGET[a] is False for a in g.ROLE_ATTRIBUTES)
        and g.ROLE_TARGET["rolcanlogin"] is True
    )


# --------------------------------------------------------------------------------------------- generated SQL


def test_the_generated_sql_resets_then_grants_and_never_uses_broad_forms():
    statements = g.grant_statements()
    revoke = next(i for i, s in enumerate(statements) if s.startswith("REVOKE ALL ON ALL TABLES"))
    assert all(i > revoke for i, s in enumerate(statements) if s.startswith("GRANT SELECT"))
    text = g.render_sql()
    assert "GRANT ALL" not in text and "SUPERUSER" not in text and "PASSWORD" not in text
    assert "ON ALL TABLES IN SCHEMA public TO" not in text  # only the REVOKE form
    assert text == g.render_sql()  # deterministic
    assert all(re.search(rf"ON {t} TO bpms_app;", text) for t in g.GRANTS)


RFC7677_SALT = "W22ZaJ0SNY7soEsUEjb6gQ=="
RFC7677_AUTH = (
    "n=user,r=rOprNGfwEbeRWgbNEkqO,r=rOprNGfwEbeRWgbNEkqO%hvYDpWUa2RaTCAfuxFIlj)hNlF$k0,s=W22ZaJ0SNY7soEsUEjb6gQ==,"
    "i=4096,c=biws,r=rOprNGfwEbeRWgbNEkqO%hvYDpWUa2RaTCAfuxFIlj)hNlF$k0"
)
GOOD = "Ab3dEf6hIj9kLm2nOp5qRs8tUv1wXy4z"  # a well-formed throwaway password (unit tests only)
LOOKS_RIGHT = dict(g.ROLE_TARGET)


def test_the_verifier_is_the_one_postgresql_would_store_rfc_7677_vector():
    import base64
    import hashlib
    import hmac

    v = g.scram_sha256_verifier("pencil", base64.b64decode(RFC7677_SALT), 4096)
    head, salt_part, keys = v.split("$")
    assert head == "SCRAM-SHA-256" and salt_part == f"4096:{RFC7677_SALT}"
    stored_key, server_key = (base64.b64decode(k) for k in keys.split(":"))
    auth = RFC7677_AUTH.encode()
    # the server signature and the client proof from RFC 7677 section 3 can only be reproduced from the right keys
    assert (
        base64.b64encode(hmac.new(server_key, auth, hashlib.sha256).digest()).decode()
        == "6rriTRBi23WpRR/wtup+mMhUZUn/dB5nLTJRsjl95G4="
    )
    proof = base64.b64decode("dHzbZapWIk4jUhN+Ute9ytag9zjfMHgsqmmiz7AndVQ=")
    client_key = bytes(
        a ^ b
        for a, b in zip(proof, hmac.new(stored_key, auth, hashlib.sha256).digest(), strict=True)
    )
    assert hashlib.sha256(client_key).digest() == stored_key


def test_each_verifier_gets_a_fresh_salt_and_never_contains_the_password():
    a, b = g.scram_sha256_verifier(GOOD), g.scram_sha256_verifier(GOOD)
    assert a != b and GOOD not in a and g._VERIFIER.fullmatch(a)


def test_a_new_role_is_created_unprivileged_with_a_hashed_password_only():
    v = g.scram_sha256_verifier(GOOD)
    sql = g.role_statement(None, v)
    assert sql is not None and sql.startswith("CREATE ROLE bpms_app ")
    for attr in (
        "LOGIN",
        "NOSUPERUSER",
        "NOCREATEDB",
        "NOCREATEROLE",
        "NOREPLICATION",
        "NOBYPASSRLS",
        "NOINHERIT",
    ):
        assert re.search(rf"\b{attr}\b", sql), attr
    assert f"PASSWORD '{v}'" in sql and GOOD not in sql
    with pytest.raises(ValueError):
        g.role_statement(None, None)  # a new role needs a password


def test_alter_names_only_the_attributes_that_are_wrong():
    # PostgreSQL 16: only a superuser may even NAME SUPERUSER in ALTER ROLE; the owner (CREATEROLE) must still be able
    # to rotate the password of a correct role, so a correct role gets no attribute keywords at all.
    assert g.role_statement(LOOKS_RIGHT, None) is None
    v = g.scram_sha256_verifier(GOOD)
    assert g.role_statement(LOOKS_RIGHT, v) == f"ALTER ROLE bpms_app PASSWORD '{v}'"
    assert (
        g.role_statement({**LOOKS_RIGHT, "rolinherit": True}, None)
        == "ALTER ROLE bpms_app NOINHERIT"
    )
    assert (
        g.role_statement({**LOOKS_RIGHT, "rolcanlogin": False}, None) == "ALTER ROLE bpms_app LOGIN"
    )
    assert (
        g.role_statement({**LOOKS_RIGHT, "rolsuper": True}, None)
        == "ALTER ROLE bpms_app NOSUPERUSER"
    )  # loud for a non-superuser
    drifted = {a: not want for a, want in g.ROLE_TARGET.items()}
    sql = g.role_statement(drifted, None)
    assert sql is not None and all(
        g._KEYWORDS[a][want] in sql.split() for a, want in g.ROLE_TARGET.items()
    )


def test_only_a_well_formed_verifier_is_ever_quoted_into_sql():
    for bad in (GOOD, "SCRAM-SHA-256$4096:abc$x:y' OR '1", "md5abcdef", ""):
        with pytest.raises(ValueError):
            g.role_statement(LOOKS_RIGHT, bad)


class FakeConn:
    """Records every statement and parameter apply() sends; answers the pg_roles lookup."""

    def __init__(self, role: dict[str, bool] | None):
        self.role, self.sent = role, []

    def __enter__(self):  # type: ignore[no-untyped-def]
        return self

    def __exit__(self, *exc):  # type: ignore[no-untyped-def]
        return False

    def execute(self, sql, params=None):  # type: ignore[no-untyped-def]
        self.sent.append((sql, params))
        row = None if self.role is None else tuple(self.role[a] for a in g.ROLE_TARGET)
        return type("R", (), {"fetchone": lambda _self: row})()

    def commit(self) -> None:
        self.sent.append(("COMMIT", None))


def run_apply(monkeypatch, role, password, rotate):  # type: ignore[no-untyped-def]
    conn = FakeConn(role)
    monkeypatch.setattr(g, "_connect", lambda url: conn)
    g.apply("postgresql://admin@h/bpms_test", password, rotate)
    return conn.sent


def test_apply_never_sends_the_plaintext_password_to_the_server(monkeypatch):
    for role, rotate in ((None, False), (LOOKS_RIGHT, True)):
        sent = run_apply(monkeypatch, role, GOOD, rotate)
        assert not any(GOOD in str(sql) or GOOD in str(params) for sql, params in sent)
        assert sum("PASSWORD 'SCRAM-SHA-256$" in str(sql) for sql, _ in sent) == 1
        assert sent[-1][0] == "COMMIT"


def test_apply_without_rotate_keeps_the_existing_password_and_needs_none(monkeypatch):
    sent = run_apply(monkeypatch, LOOKS_RIGHT, None, False)
    assert not any("PASSWORD" in str(sql) or "ROLE bpms_app" in str(sql) for sql, _ in sent)
    assert any(str(sql).startswith("GRANT SELECT") for sql, _ in sent)
    sent = run_apply(
        monkeypatch, {**LOOKS_RIGHT, "rolinherit": True}, None, False
    )  # drift is still corrected
    assert ("ALTER ROLE bpms_app NOINHERIT", None) in sent


def test_apply_refuses_a_weak_password_before_touching_the_role(monkeypatch):
    with pytest.raises(SystemExit):
        run_apply(monkeypatch, None, "short", False)
    with pytest.raises(SystemExit):
        run_apply(monkeypatch, LOOKS_RIGHT, None, True)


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
