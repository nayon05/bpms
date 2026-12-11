"""Real-PostgreSQL fixtures. Skipped entirely unless TEST_DATABASE_URL is set.

WARNING: point TEST_DATABASE_URL at a throwaway database. test_migrations downgrades to base.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import DBAPIError

URL = os.environ.get("TEST_DATABASE_URL")
BACKEND = Path(__file__).resolve().parents[2]


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if URL:
        return
    skip = pytest.mark.skip(reason="TEST_DATABASE_URL not set (needs real PostgreSQL+PostGIS)")
    for item in items:
        if "integration" in str(item.fspath):
            item.add_marker(skip)


def alembic_config() -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", URL or "")
    return cfg


@pytest.fixture(scope="session")
def migrated() -> Iterator[None]:
    cfg = alembic_config()
    command.upgrade(cfg, "head")
    yield


@pytest.fixture
def conn(migrated: None) -> Iterator[Connection]:
    engine = create_engine(URL)  # type: ignore[arg-type]
    with engine.connect() as c:
        outer = c.begin()
        try:
            yield c
        finally:
            outer.rollback()
    engine.dispose()


def expect_db_error(conn: Connection, sql: str, params: dict[str, object] | None = None) -> str:
    """Run SQL expecting failure; uses a SAVEPOINT so the outer test transaction survives."""
    with pytest.raises(DBAPIError) as exc:
        with conn.begin_nested():
            conn.execute(text(sql), params or {})
    return str(exc.value)


class Seed:
    def __init__(self, conn: Connection) -> None:
        self.c = conn

    def one(self, sql: str, **p: object) -> int:
        return int(self.c.execute(text(sql), p).scalar_one())

    def zone(self, code: str = "Z1") -> int:
        return self.one("INSERT INTO zones (code, name) VALUES (:c, :c) RETURNING id", c=code)

    def pbs(self, zone_id: int, code: str = "P1") -> int:
        return self.one(
            "INSERT INTO pbs (zone_id, code, name) VALUES (:z, :c, :c) RETURNING id",
            z=zone_id,
            c=code,
        )

    def grid(self, code: str = "G1") -> int:
        return self.one("INSERT INTO grids (code, name) VALUES (:c, :c) RETURNING id", c=code)

    def feeder(self, grid_id: int, code: str = "F1") -> int:
        return self.one(
            "INSERT INTO feeders (grid_id, code, name) VALUES (:g, :c, :c) RETURNING id",
            g=grid_id,
            c=code,
        )

    def user(self, email: str = "u@example.test") -> int:
        return self.one(
            "INSERT INTO users (email, full_name, password_hash) "
            "VALUES (:e, 'U', 'x') RETURNING id",
            e=email,
        )

    def assignment(self, feeder_id: int, pbs_id: int, start: str, end: str | None = None) -> int:
        # created_at is set to the real insert instant: its column default now() is the TRANSACTION start, which is constant inside a
        # test transaction and made rows created after an as-of cutoff look older than the cutoff (as-of reconstruction reads created_at).
        return self.one(
            "INSERT INTO feeder_pbs_assignments (feeder_id, pbs_id, effective_from, "
            "effective_to, created_at) VALUES (:f, :p, :s, :e, clock_timestamp()) RETURNING id",
            f=feeder_id,
            p=pbs_id,
            s=start,
            e=end,
        )

    def schedule_version(self, version_no: int = 1) -> int:
        """The id of a version of the seeded STANDARD-60-BEGINNING schedule (migration 0021 seeds v1)."""
        return self.one(
            "SELECT v.id FROM operational_schedule_versions v JOIN operational_schedules s ON s.id = v.schedule_id "
            "WHERE s.schedule_key = 'STANDARD-60-BEGINNING' AND v.version_no = :n",
            n=version_no,
        )

    def new_schedule_version(self, version_no: int) -> int:
        """A further immutable version with the (only supported) standard parameters, to test resolution by date."""
        return self.one(
            "INSERT INTO operational_schedule_versions (schedule_id, version_no, timezone, day_start_minute, "
            "period_minutes, period_convention, grace_minutes, late_entry_policy) "
            "SELECT schedule_id, :n, timezone, day_start_minute, period_minutes, period_convention, grace_minutes, "
            "late_entry_policy FROM operational_schedule_versions WHERE id = :v RETURNING id",
            n=version_no,
            v=self.schedule_version(1),
        )

    def schedule(
        self,
        pbs_id: int,
        start: str = "2020-01-01",
        end: str | None = None,
        version_id: int | None = None,
    ) -> int:
        """Assign an operational schedule version to a PBS (default: the standard v1, open-ended). Entries are never written
        without one (fail closed), so every test that writes entries through the API needs this."""
        return self.one(
            "INSERT INTO pbs_operational_schedule_assignments (pbs_id, schedule_version_id, effective_from, effective_to) "
            "VALUES (:p, :v, :s, :e) RETURNING id",
            p=pbs_id,
            v=version_id or self.schedule_version(1),
            s=start,
            e=end,
        )

    def _has_demand_source(self) -> bool:
        """False while a migration test holds the schema below 0037 (the column does not exist there yet)."""
        return bool(
            self.c.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = "
                    "'hourly_power_entries' AND column_name = 'demand_source')"
                )
            ).scalar_one()
        )

    def entry(
        self,
        assignment_id: int,
        feeder_id: int,
        pbs_id: int,
        user_id: int,
        date: str = "2026-01-15",
        hour: int = 0,
        **extra: object,
    ) -> int:
        cols = {"received_from_grid_mw": 10, "demand_mw": 12, **extra}
        if "demand_mw" in cols and "demand_source" not in cols and self._has_demand_source():
            cols["demand_source"] = (
                "ENTERED"  # a row with a typed demand models HISTORY (DEM-1, migration 0037)
            )
        names = ", ".join(cols)
        binds = ", ".join(f":{k}" for k in cols)
        return self.one(
            f"INSERT INTO hourly_power_entries (assignment_id, feeder_id, pbs_id, entry_date, "  # noqa: S608 - test-owned constant SQL fragments, no outside input
            f"entry_hour, entered_by, {names}) VALUES (:a, :f, :p, :d, :h, :u, {binds}) RETURNING id",
            a=assignment_id,
            f=feeder_id,
            p=pbs_id,
            d=date,
            h=hour,
            u=user_id,
            **cols,
        )


@pytest.fixture
def seed(conn: Connection) -> Seed:
    return Seed(conn)


@pytest.fixture
def client(conn: Connection):  # type: ignore[no-untyped-def]
    """TestClient whose DB sessions run inside the test's rolled-back transaction (SAVEPOINT mode)."""
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import Session

    from app.database import get_db
    from app.features.auth import rate_limits
    from app.main import create_app

    rate_limits.reset_all()
    app = create_app()

    def override() -> Iterator[Session]:
        with Session(
            bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False
        ) as s:
            yield s

    app.dependency_overrides[get_db] = override
    # https, like production: the Secure refresh cookie is stored and sent back (B4).
    yield TestClient(app, base_url="https://testserver")
    rate_limits.reset_all()
