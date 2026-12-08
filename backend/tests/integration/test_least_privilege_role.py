"""The least-privilege runtime role, proven by BEHAVIOUR against real PostgreSQL.

OPT-IN: creating a login role changes the whole database cluster, so this runs only when you set
  TEST_DB_ADMIN_URL   a connection that may CREATE ROLE and GRANT on the throwaway test database
  TEST_APP_ROLE_PASSWORD   the password to give the role bpms_app (any throwaway value)
It never runs by accident, and it only ever touches the database named in TEST_DATABASE_URL.
"""
import os
from urllib.parse import urlsplit, urlunsplit

import pytest

psycopg = pytest.importorskip("psycopg")

from scripts import db_grants as g  # noqa: E402

ADMIN = os.environ.get("TEST_DB_ADMIN_URL")
PASSWORD = os.environ.get("TEST_APP_ROLE_PASSWORD")
pytestmark = pytest.mark.skipif(not (ADMIN and PASSWORD), reason="opt-in: set TEST_DB_ADMIN_URL and TEST_APP_ROLE_PASSWORD")


def app_conninfo() -> str:
    parts = urlsplit(g.to_conninfo(str(ADMIN)))
    host = parts.hostname or "localhost"
    netloc = f"{g.APP_ROLE}:{PASSWORD}@{host}" + (f":{parts.port}" if parts.port else "")
    return urlunsplit((parts.scheme, netloc, parts.path, "", ""))


@pytest.fixture(scope="module")
def configured(migrated: None) -> None:
    g.apply(str(ADMIN), PASSWORD, rotate=True)


def test_the_live_database_matches_the_matrix_exactly(configured: None) -> None:
    assert g.verify(str(ADMIN)) == []


def run_denied(sql: str) -> None:
    with psycopg.connect(app_conninfo(), autocommit=False) as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(sql)  # type: ignore[arg-type]
        conn.rollback()


@pytest.mark.parametrize("sql", [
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
])
def test_dangerous_statements_are_refused_to_the_runtime_role(configured: None, sql: str) -> None:
    run_denied(sql)


def test_the_runtime_role_can_still_do_its_job(configured: None) -> None:
    with psycopg.connect(app_conninfo(), autocommit=False) as conn:
        assert conn.execute("SELECT count(*) FROM zones").fetchone() is not None
        conn.execute("INSERT INTO zones (code, name) VALUES ('LP-TEST', 'least privilege probe')")   # identity needs sequence USAGE
        conn.execute("UPDATE zones SET name = 'renamed' WHERE code = 'LP-TEST'")
        conn.execute("DELETE FROM zones WHERE code = 'LP-TEST'")
        conn.rollback()                                                                              # leave nothing behind


def test_applying_twice_changes_nothing(configured: None) -> None:
    g.apply(str(ADMIN), None, rotate=False)
    assert g.verify(str(ADMIN)) == []
