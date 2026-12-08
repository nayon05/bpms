"""Run on a THROWAWAY database: downgrades to base then upgrades again."""
from alembic import command
from sqlalchemy import create_engine, inspect

from app.database import Base
from app.models import *  # noqa: F401,F403
from tests.integration.conftest import URL, alembic_config


def test_upgrade_downgrade_upgrade(migrated: None) -> None:
    cfg = alembic_config()
    command.downgrade(cfg, "base")
    engine = create_engine(URL)  # type: ignore[arg-type]
    assert "zones" not in inspect(engine).get_table_names()
    command.upgrade(cfg, "head")
    assert "audit_logs" in inspect(engine).get_table_names()
    engine.dispose()


def test_orm_matches_database_columns(migrated: None) -> None:
    engine = create_engine(URL)  # type: ignore[arg-type]
    insp = inspect(engine)
    for table in Base.metadata.sorted_tables:
        db_cols = {c["name"] for c in insp.get_columns(table.name)}
        assert {c.name for c in table.columns} == db_cols, f"drift in {table.name}"
    engine.dispose()
