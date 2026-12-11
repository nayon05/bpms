"""Least-privilege database role for the API and the worker (backlog F1).

Why: the application connects with ONE role. If that role owned the tables (or were a superuser) a SQL-injection or a
bug could rewrite history, truncate the audit log or drop tables, and the append-only triggers could be disabled by
the owner. The runtime role created here owns nothing, cannot create objects, and has only the privileges the code
really uses, listed once, below, in GRANTS. Migrations keep running as the owner role (never as this one).

    python -m scripts.db_grants --print-sql     # the grant statements (also committed in deploy/postgres/)
    python -m scripts.db_grants --check         # fail if the committed SQL file is stale (CI)
    python -m scripts.db_grants --apply         # needs DATABASE_ADMIN_URL (owner/superuser) [+ APP_DB_PASSWORD]
    python -m scripts.db_grants --verify        # compare the live database with GRANTS; exit 1 on any difference

The plaintext password never reaches the server: it is hashed here into a SCRAM-SHA-256 verifier, which is what
PostgreSQL stores anyway, so an error CONTEXT or the server log can at most show that hash (an earlier version expanded
the plaintext server-side, and PostgreSQL echoed it into errors and the log). Everything above the "database access"
section is pure (no database) and unit-tested.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import os
import re
import secrets
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path

APP_ROLE = "bpms_app"
SELECT, INSERT, UPDATE, DELETE = "SELECT", "INSERT", "UPDATE", "DELETE"
ALL_TABLE_PRIVS = (SELECT, INSERT, UPDATE, DELETE, "TRUNCATE", "REFERENCES", "TRIGGER")

_RW = frozenset({SELECT, INSERT, UPDATE, DELETE})
_NO_DELETE = frozenset({SELECT, INSERT, UPDATE})

# table -> privileges the RUNTIME role needs. Reasons are in the comments; tests tie this to the code and migrations.
GRANTS: dict[str, frozenset[str]] = {
    # master data: full CRUD (deletes are refused by foreign keys when data depends on a row)
    "zones": _RW,
    "pbs": _RW,
    "grids": _RW,
    "feeders": _RW,
    "feeder_pbs_assignments": _RW,
    # 0039: the organization hierarchy (BREB) is seeded by the migration; nothing at runtime may change it
    "organizations": frozenset({SELECT}),
    # accounts: nobody is deleted (deactivated instead); roles and permissions are seeded by migrations, read-only here
    "users": _NO_DELETE,
    "roles": frozenset({SELECT}),
    "permissions": frozenset({SELECT}),
    "role_permissions": frozenset({SELECT}),
    "user_roles": frozenset({SELECT, INSERT, DELETE}),  # a role change deletes then inserts
    "refresh_tokens": _RW,  # rotated, revoked, purged by MAINTENANCE
    # measurements: never deleted; corrections are revisions, written by a trigger running as the CALLER
    "hourly_power_entries": _NO_DELETE,
    "hourly_power_entry_revisions": frozenset({SELECT, INSERT}),  # append-only
    "feeder_pbs_assignment_revisions": frozenset(
        {SELECT, INSERT}
    ),  # append-only (C8; written by trigger as the caller)
    "tou_holiday_calendar_revisions": frozenset(
        {SELECT, INSERT}
    ),  # append-only (B5; written by trigger as the caller)
    "pbs_tou_assignment_history": frozenset(
        {SELECT, INSERT}
    ),  # append-only (B7; written by trigger as the caller)
    "audit_logs": frozenset({SELECT, INSERT}),  # append-only
    # forecasting
    "ml_target_definitions": _RW,  # a DRAFT may be deleted
    "ml_model_versions": _NO_DELETE,
    "ml_training_runs": _NO_DELETE,  # evidence: never deleted
    "background_jobs": _RW,
    "worker_status": _RW,  # queue bookkeeping, purged by MAINTENANCE
    "power_forecasts": frozenset(
        {SELECT, INSERT, DELETE}
    ),  # inserted once, never edited; retention purge
    "anomaly_detections": _NO_DELETE,  # flags are evidence; only the review changes
    "anomaly_flat_run_versions": frozenset(
        {SELECT, INSERT, DELETE}
    ),  # U-8: immutable (trigger); DELETE only cancels a not-yet-effective one
    "entry_eligibility_policy_versions": frozenset(
        {SELECT, INSERT, DELETE}
    ),  # D-02: immutable (trigger); DELETE only cancels a not-yet-effective one
    "report_viewer_pbs_grants": frozenset(
        {SELECT, INSERT, UPDATE}
    ),  # D-04: history (no DELETE); UPDATE only records a revocation (trigger)
    "admin_delegation_versions": frozenset(
        {SELECT, INSERT}
    ),  # D-05: immutable history (trigger refuses UPDATE and DELETE)
    "holiday_coverage_versions": frozenset(
        {SELECT, INSERT}
    ),  # D-07: immutable history (trigger refuses UPDATE and DELETE)
    "model_drift_checks": _NO_DELETE,  # monitoring evidence; only a CHECK_FAILED placeholder may be rewritten
    # operational schedules (Task 3): nothing at runtime writes them yet; the admin API (Task 5) widens this deliberately.
    # The migration role seeds them; versions are immutable (trigger) so no runtime privilege beyond reading is ever needed.
    "operational_schedules": frozenset({SELECT, INSERT}),
    "operational_schedule_versions": frozenset({SELECT, INSERT}),
    "operational_grace_versions": frozenset(
        {SELECT, INSERT, DELETE}
    ),  # B1: immutable (trigger); DELETE only cancels a not-yet-effective one
    "pbs_operational_schedule_assignments": frozenset(
        {SELECT, INSERT, UPDATE, DELETE}
    ),  # change closes a row; a future row can be deleted
    # TOU schedules (Task 4): same reasoning; the admin API (Task 5) widens this deliberately. Versions/bands/holidays are
    # protected by triggers, so even a later write privilege cannot rewrite an ACTIVE version or a holiday entry.
    "tou_schedules": frozenset({SELECT, INSERT}),
    "tou_schedule_versions": frozenset({SELECT, INSERT, UPDATE}),  # UPDATE = activate/retire
    "tou_time_bands": frozenset(
        {SELECT, INSERT, DELETE}
    ),  # a DRAFT's bands are replaced (the guard trigger refuses any other state)
    "tou_holiday_calendar_entries": frozenset(
        {SELECT, INSERT, UPDATE}
    ),  # UPDATE only sets the revoke columns, once (trigger)
    "pbs_tou_schedule_assignments": frozenset({SELECT, INSERT, UPDATE, DELETE}),
}

# Tables the app must never be able to change or remove, whatever else is edited here (pinned by a test).
APPEND_ONLY = frozenset(
    {
        "audit_logs",
        "hourly_power_entry_revisions",
        "feeder_pbs_assignment_revisions",
        "tou_holiday_calendar_revisions",
        "pbs_tou_assignment_history",
    }
)
# Tables the code locks with SELECT ... FOR UPDATE, which PostgreSQL only allows with UPDATE privilege (pinned by a test).
ROW_LOCKED = frozenset(
    {
        "background_jobs",
        "pbs",
        "users",
        "refresh_tokens",
        "ml_target_definitions",
        "ml_model_versions",
        "ml_training_runs",
        "anomaly_detections",
        "grids",
        "feeder_pbs_assignments",
        "feeders",
        "hourly_power_entries",
        "pbs_operational_schedule_assignments",
        "pbs_tou_schedule_assignments",
        "tou_schedule_versions",
        "tou_holiday_calendar_entries",
    }
)
# Present in a PostGIS database but not ours; PUBLIC can already read it.
IGNORED_TABLES = frozenset({"spatial_ref_sys"})

MIN_PASSWORD_LENGTH = 24
_URL_SAFE = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.~")

ROLE_ATTRIBUTES = (
    "rolsuper",
    "rolcreatedb",
    "rolcreaterole",
    "rolreplication",
    "rolbypassrls",
    "rolinherit",
)  # must all be false
# The runtime role's complete attribute set (pg_roles column -> wanted value) and the keywords that set each value.
ROLE_TARGET: dict[str, bool] = {
    "rolcanlogin": True,
    "rolsuper": False,
    "rolcreatedb": False,
    "rolcreaterole": False,
    "rolreplication": False,
    "rolbypassrls": False,
    "rolinherit": False,
}
_KEYWORDS: dict[str, dict[bool, str]] = {
    "rolcanlogin": {True: "LOGIN", False: "NOLOGIN"},
    "rolsuper": {True: "SUPERUSER", False: "NOSUPERUSER"},
    "rolcreatedb": {True: "CREATEDB", False: "NOCREATEDB"},
    "rolcreaterole": {True: "CREATEROLE", False: "NOCREATEROLE"},
    "rolreplication": {True: "REPLICATION", False: "NOREPLICATION"},
    "rolbypassrls": {True: "BYPASSRLS", False: "NOBYPASSRLS"},
    "rolinherit": {True: "INHERIT", False: "NOINHERIT"},
}
SCRAM_ITERATIONS = 4096  # PostgreSQL's default scram_iterations
_VERIFIER = re.compile(r"SCRAM-SHA-256\$[0-9]+:[A-Za-z0-9+/]+=*\$[A-Za-z0-9+/]+=*:[A-Za-z0-9+/]+=*")
SQL_FILE = Path(__file__).resolve().parents[2] / "deploy" / "postgres" / "app_role_grants.sql"
HEADER = (
    "-- GENERATED by `python -m scripts.db_grants --print-sql`. Do not edit: change GRANTS in backend/scripts/db_grants.py.\n"
    "-- Run it with `python -m scripts.db_grants --apply` (which also creates the role), as the table OWNER or a superuser.\n"
    "-- Re-run it after every migration that adds a table: `--verify` and the unit tests fail until the table is classified.\n"
)


# ----------------------------------------------------------------------------------------------- pure: generation


def grant_statements(role: str = APP_ROLE) -> list[str]:
    """Idempotent: everything the role may hold on tables is reset first, then granted explicitly."""
    out = [
        f"DO $$ BEGIN EXECUTE format('GRANT CONNECT ON DATABASE %I TO {role}', current_database()); END $$",
        f"REVOKE CREATE ON SCHEMA public FROM {role}",
        f"GRANT USAGE ON SCHEMA public TO {role}",
        f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {role}",
        f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {role}",
    ]
    for table in sorted(GRANTS):
        privs = ", ".join(p for p in ALL_TABLE_PRIVS if p in GRANTS[table])
        out.append(f"GRANT {privs} ON {table} TO {role}")
    out.append(
        f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role}"
    )  # identity columns
    return out


def render_sql(role: str = APP_ROLE) -> str:
    return HEADER + "\n".join(f"{s};" for s in grant_statements(role)) + "\n"


def scram_sha256_verifier(
    password: str, salt: bytes | None = None, iterations: int = SCRAM_ITERATIONS
) -> str:
    """The SCRAM-SHA-256 verifier PostgreSQL stores for `password` (RFC 5802/7677, the format libpq's PQencryptPasswordConn
    produces). The plaintext never leaves this process: PostgreSQL stores a pre-hashed verifier as is, so a failing
    statement can only ever echo this hash into an error message or the server log. SASLprep is the identity here because
    password_problem() admits URL-safe ASCII only."""
    salt = secrets.token_bytes(16) if salt is None else salt
    salted = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
    stored_key = hashlib.sha256(client_key).digest()
    server_key = hmac.new(salted, b"Server Key", hashlib.sha256).digest()

    def b64(raw: bytes) -> str:
        return base64.b64encode(raw).decode("ascii")

    return f"SCRAM-SHA-256${iterations}:{b64(salt)}${b64(stored_key)}:{b64(server_key)}"


def role_statement(current: Mapping[str, bool] | None, verifier: str | None) -> str | None:
    """CREATE (current is None) or ALTER the runtime role so it holds exactly ROLE_TARGET; None when nothing changes.

    ALTER names only the attributes that are wrong: PostgreSQL 16 lets only a superuser even NAME the SUPERUSER attribute
    (and REPLICATION/BYPASSRLS need the caller to hold them), so always writing NOSUPERUSER made --rotate-password fail for
    the table owner. A role that really is a superuser still produces NOSUPERUSER, which a non-superuser cannot run: loud.
    The password, if any, is a SCRAM verifier (never plaintext), checked against its format before it is quoted."""
    if verifier is not None and not _VERIFIER.fullmatch(verifier):
        raise ValueError("not a SCRAM-SHA-256 verifier")
    if current is None:
        if verifier is None:
            raise ValueError("a new role needs a password")
        attrs = " ".join(_KEYWORDS[a][want] for a, want in ROLE_TARGET.items())
        return f"CREATE ROLE {APP_ROLE} {attrs} PASSWORD '{verifier}'"
    changes = [
        _KEYWORDS[a][want] for a, want in ROLE_TARGET.items() if bool(current.get(a)) != want
    ]
    if verifier is not None:
        changes.append(f"PASSWORD '{verifier}'")
    return f"ALTER ROLE {APP_ROLE} {' '.join(changes)}" if changes else None


def password_problem(password: str | None) -> str | None:
    """Why this cannot be the runtime role's password, or None. It ends up inside DATABASE_URL, so it must be URL-safe."""
    if not password:
        return "APP_DB_PASSWORD is empty"
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"APP_DB_PASSWORD must be at least {MIN_PASSWORD_LENGTH} characters"
    if not set(password) <= _URL_SAFE:
        return "APP_DB_PASSWORD may contain only letters, digits and - _ . ~ (it is placed inside a database URL)"
    if len(set(password)) < 8:
        return "APP_DB_PASSWORD looks repetitive; generate a random one"
    return None


def to_conninfo(url: str) -> str:
    """SQLAlchemy URL (postgresql+psycopg://...) to a libpq URL psycopg accepts."""
    for prefix in ("postgresql+psycopg://", "postgresql+psycopg2://"):
        if url.startswith(prefix):
            return "postgresql://" + url[len(prefix) :]
    if url.startswith(("postgresql://", "postgres://")):
        return url
    raise ValueError("expected a postgresql:// or postgresql+psycopg:// URL")


def expected_table_privileges() -> dict[str, frozenset[str]]:
    return dict(GRANTS)


def compare_privileges(
    expected: Mapping[str, frozenset[str]],
    actual: Mapping[str, Iterable[str]],
) -> list[str]:
    """Differences between GRANTS and what the database reports for the role. Empty list = exactly right."""
    problems: list[str] = []
    for table in sorted(set(expected) | set(actual)):
        if table in IGNORED_TABLES:
            continue
        want = set(expected.get(table, frozenset()))
        have = set(actual.get(table, ()))
        if table not in expected and have:
            problems.append(f"{table}: not classified in GRANTS but the role holds {sorted(have)}")
        elif table not in actual:
            problems.append(
                f"{table}: listed in GRANTS but missing from the database (migration not applied?)"
            )
        else:
            if want - have:
                problems.append(f"{table}: missing {sorted(want - have)}")
            if have - want:
                problems.append(f"{table}: has too much {sorted(have - want)}")
    return problems


# ------------------------------------------------------------------------------------------- database access (thin)


def _connect(url: str):  # type: ignore[no-untyped-def]
    import psycopg  # imported lazily so the pure parts (and their tests) need no driver

    return psycopg.connect(to_conninfo(url))


def fetch_role(conn) -> dict[str, bool] | None:  # type: ignore[no-untyped-def]
    row = conn.execute(  # the column names are the constants above; the role name is bound
        f"SELECT {', '.join(ROLE_TARGET)} FROM pg_roles WHERE rolname = %s",  # noqa: S608
        (APP_ROLE,),
    ).fetchone()
    return None if row is None else dict(zip(ROLE_TARGET, (bool(v) for v in row), strict=True))


def apply(admin_url: str, password: str | None, rotate: bool) -> None:
    """Create the role if missing, correct any drifted attribute, set the password only on creation or rotate, grant."""
    with _connect(admin_url) as conn:
        current = fetch_role(conn)
        verifier = None
        if current is None or rotate:
            problem = password_problem(password)
            if problem:
                raise SystemExit(
                    f"{problem} (required to create the role or to rotate its password)"
                )
            verifier = scram_sha256_verifier(str(password))
        role_sql = role_statement(current, verifier)
        if role_sql is not None:
            conn.execute(role_sql)
        for statement in grant_statements():
            conn.execute(statement)
        conn.commit()


def fetch_actual(conn) -> dict[str, set[str]]:  # type: ignore[no-untyped-def]
    rows = conn.execute(
        "SELECT c.relname, p.priv, has_table_privilege(%s, c.oid, p.priv) "
        "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "CROSS JOIN unnest(%s::text[]) AS p(priv) "
        "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')",
        (APP_ROLE, list(ALL_TABLE_PRIVS)),
    ).fetchall()
    actual: dict[str, set[str]] = {}
    for table, priv, granted in rows:
        actual.setdefault(table, set())
        if granted:
            actual[table].add(priv)
    return actual


def verify(admin_url: str) -> list[str]:
    problems: list[str] = []
    with _connect(admin_url) as conn:
        role = conn.execute(  # the column names are the constants above; the role name is bound
            f"SELECT {', '.join(ROLE_ATTRIBUTES)} FROM pg_roles WHERE rolname = %s",  # noqa: S608
            (APP_ROLE,),
        ).fetchone()
        if role is None:
            return [f"role {APP_ROLE} does not exist (run --apply)"]
        for name, value in zip(ROLE_ATTRIBUTES, role, strict=True):
            if value:
                problems.append(f"role attribute {name} must be false")
        if conn.execute(
            "SELECT has_schema_privilege(%s, 'public', 'CREATE')", (APP_ROLE,)
        ).fetchone()[0]:
            problems.append("the role can CREATE objects in schema public")
        owned = conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tableowner = %s",
            (APP_ROLE,),
        ).fetchall()
        if owned:
            problems.append(
                f"the role OWNS tables {sorted(r[0] for r in owned)}; owners can disable triggers"
            )
        problems += compare_privileges(expected_table_privileges(), fetch_actual(conn))
    return problems


# ------------------------------------------------------------------------------------------------------------ CLI


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="scripts.db_grants", description=__doc__.split("\n")[0])
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--print-sql", action="store_true")
    group.add_argument(
        "--check", action="store_true", help="fail if deploy/postgres/app_role_grants.sql is stale"
    )
    group.add_argument("--apply", action="store_true")
    group.add_argument("--verify", action="store_true")
    ap.add_argument(
        "--rotate-password",
        action="store_true",
        help="with --apply: set APP_DB_PASSWORD on an existing role",
    )
    args = ap.parse_args(argv)

    if args.print_sql:
        sys.stdout.write(render_sql())
        return 0
    if args.check:
        current = SQL_FILE.read_text(encoding="utf-8") if SQL_FILE.exists() else ""
        if current != render_sql():
            print(
                f"{SQL_FILE} is stale: run `python -m scripts.db_grants --print-sql > deploy/postgres/app_role_grants.sql`"
            )
            return 1
        print("app_role_grants.sql is up to date")
        return 0

    admin_url = os.environ.get("DATABASE_ADMIN_URL")
    if not admin_url:
        print("DATABASE_ADMIN_URL (an owner or superuser connection) is required")
        return 2
    if args.apply:
        apply(admin_url, os.environ.get("APP_DB_PASSWORD"), args.rotate_password)
        print(f"role {APP_ROLE} configured; run --verify to confirm")
        return 0
    problems = verify(admin_url)
    for p in problems:
        print("PROBLEM:", p)
    print("least-privilege role verified" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
