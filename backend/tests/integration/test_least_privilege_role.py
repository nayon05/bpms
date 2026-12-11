"""The least-privilege runtime role, proven by BEHAVIOUR against real PostgreSQL.

OPT-IN: roles are cluster-wide, so this runs only when you set
  TEST_DB_ADMIN_URL        a connection to the THROWAWAY test database that may CREATE ROLE and GRANT there
                           (the table owner or a superuser; it must name the same host, port and database as
                           TEST_DATABASE_URL, and that database name must contain "test", or every test FAILS)
  TEST_APP_ROLE_PASSWORD   the CURRENT password of bpms_app if the role already exists (it is cluster-wide: the
                           development API logs in with the same role), or the password to create it with
Grants are applied to the test database only. The existing role's password is never changed: if
TEST_APP_ROLE_PASSWORD does not open a session as bpms_app, the tests fail with an explanation instead of rotating a
password that other databases in the cluster depend on.
"""

import os
from urllib.parse import urlsplit, urlunsplit

import pytest

psycopg = pytest.importorskip("psycopg")

from scripts import db_grants as g  # noqa: E402

ADMIN = os.environ.get("TEST_DB_ADMIN_URL")
PASSWORD = os.environ.get("TEST_APP_ROLE_PASSWORD")
pytestmark = pytest.mark.skipif(
    not (ADMIN and PASSWORD), reason="opt-in: set TEST_DB_ADMIN_URL and TEST_APP_ROLE_PASSWORD"
)


def target(url: str) -> tuple[str, int, str]:
    parts = urlsplit(g.to_conninfo(url))
    return (parts.hostname or "localhost", parts.port or 5432, parts.path.lstrip("/"))


def target_problem(admin_url: str, test_url: str | None) -> str | None:
    """Why the admin URL must not be used here (no credentials in the message), or None."""
    if not test_url:
        return "TEST_DATABASE_URL is not set"
    admin, test = target(admin_url), target(test_url)
    if admin != test:
        return f"TEST_DB_ADMIN_URL targets {admin}, TEST_DATABASE_URL targets {test}: they must name the same database"
    if "test" not in admin[2]:
        return f"database {admin[2]!r} does not look like a throwaway test database (its name must contain 'test')"
    return None


def app_conninfo() -> str:
    host, port, db = target(str(ADMIN))
    return urlunsplit(("postgresql", f"{g.APP_ROLE}:{PASSWORD}@{host}:{port}", f"/{db}", "", ""))


def app_can_log_in() -> bool:
    try:
        with psycopg.connect(app_conninfo()) as conn:
            return conn.execute("SELECT current_user").fetchone()[0] == g.APP_ROLE
    except psycopg.OperationalError:
        return False


@pytest.fixture(scope="module")
def configured(migrated: None) -> None:
    problem = target_problem(str(ADMIN), os.environ.get("TEST_DATABASE_URL"))
    if problem:
        pytest.fail(f"refusing to apply grants: {problem}")
    g.apply(
        str(ADMIN), PASSWORD, rotate=False
    )  # creates the role if missing; an existing password is left alone
    if not app_can_log_in():
        pytest.fail(
            "TEST_APP_ROLE_PASSWORD does not log in as bpms_app. The role is cluster-wide and already exists with "
            "another password (the development API may depend on it), so it is not rotated here: set "
            "TEST_APP_ROLE_PASSWORD to the runtime password, or rotate deliberately with `scripts.db_grants`."
        )


def test_the_target_guard_refuses_anything_but_the_same_throwaway_database() -> None:
    url = "postgresql+psycopg://u:secret-pw@db.local:5434/bpms_test"
    assert target_problem(url.replace("+psycopg", ""), url) is None
    assert "same database" in str(target_problem(url.replace("bpms_test", "bpms"), url))
    assert "same database" in str(target_problem(url.replace("5434", "5432"), url))
    assert "throwaway" in str(
        target_problem(url.replace("bpms_test", "bpms"), url.replace("bpms_test", "bpms"))
    )
    assert "not set" in str(target_problem(url, None))
    assert "secret-pw" not in str(target_problem(url.replace("bpms_test", "bpms"), url))


def test_the_live_database_matches_the_matrix_exactly(configured: None) -> None:
    assert g.verify(str(ADMIN)) == []


def run_denied(sql: str) -> None:
    with psycopg.connect(app_conninfo(), autocommit=False) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(sql)  # type: ignore[arg-type]
        conn.rollback()


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE audit_logs SET action = 'tampered'",
        "DELETE FROM audit_logs",
        "TRUNCATE audit_logs",
        "UPDATE hourly_power_entry_revisions SET change_reason = 'tampered'",
        "DELETE FROM hourly_power_entry_revisions",
        "DELETE FROM hourly_power_entries",
        "TRUNCATE hourly_power_entries CASCADE",
        "DELETE FROM ml_model_versions",
        "DELETE FROM anomaly_detections",
        "DELETE FROM users",
        "UPDATE power_forecasts SET predicted_mw = 0",
        "UPDATE roles SET name = 'x'",
        "INSERT INTO permissions (code) VALUES ('forged:permission')",
        "CREATE TABLE sneaky (i int)",
        "DROP TABLE zones",
        "ALTER TABLE audit_logs DISABLE TRIGGER ALL",
        "CREATE SCHEMA sneaky",
    ],
)
def test_dangerous_statements_are_refused_to_the_runtime_role(configured: None, sql: str) -> None:
    run_denied(sql)


def test_the_runtime_role_can_still_do_its_job(configured: None) -> None:
    with psycopg.connect(app_conninfo(), autocommit=False) as conn:
        assert conn.execute("SELECT count(*) FROM zones").fetchone() is not None
        conn.execute(
            "INSERT INTO zones (code, name) VALUES ('LP-TEST', 'least privilege probe')"
        )  # identity needs sequence USAGE
        conn.execute("UPDATE zones SET name = 'renamed' WHERE code = 'LP-TEST'")
        conn.execute("DELETE FROM zones WHERE code = 'LP-TEST'")
        conn.rollback()  # leave nothing behind


def test_applying_twice_changes_nothing(configured: None) -> None:
    g.apply(str(ADMIN), None, rotate=False)
    assert g.verify(str(ADMIN)) == []


def test_the_stored_password_is_a_scram_verifier_and_the_role_is_exactly_as_specified(
    configured: None,
) -> None:
    with psycopg.connect(g.to_conninfo(str(ADMIN))) as conn:
        assert g.fetch_role(conn) == g.ROLE_TARGET
        if not conn.execute(
            "SELECT rolsuper FROM pg_roles WHERE rolname = current_user"
        ).fetchone()[0]:
            pytest.skip("pg_authid (the stored verifier) is readable by a superuser only")
        stored = conn.execute(
            "SELECT rolpassword FROM pg_authid WHERE rolname = %s", (g.APP_ROLE,)
        ).fetchone()[0]
    assert stored.startswith("SCRAM-SHA-256$") and PASSWORD not in stored


def test_a_verifier_computed_here_is_accepted_by_the_server_for_login(configured: None) -> None:
    # Proven on a temporary role, so bpms_app's stored password is never re-set by the test suite.
    import secrets

    name, password = f"bpms_lp_probe_{secrets.token_hex(4)}", secrets.token_urlsafe(24)
    host, port, db = target(str(ADMIN))
    with psycopg.connect(g.to_conninfo(str(ADMIN)), autocommit=True) as admin:
        admin.execute(
            f"CREATE ROLE {name} LOGIN NOINHERIT PASSWORD '{g.scram_sha256_verifier(password)}'"
        )  # type: ignore[arg-type]
        try:
            with psycopg.connect(
                urlunsplit(("postgresql", f"{name}:{password}@{host}:{port}", f"/{db}", "", ""))
            ) as probe:
                assert probe.execute("SELECT current_user").fetchone()[0] == name
            with pytest.raises(psycopg.OperationalError):
                psycopg.connect(
                    urlunsplit(
                        ("postgresql", f"{name}:wrong-{password}@{host}:{port}", f"/{db}", "", "")
                    )
                )
        finally:
            admin.execute(f"DROP ROLE {name}")  # type: ignore[arg-type]
