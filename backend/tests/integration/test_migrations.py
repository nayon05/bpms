"""Run on a THROWAWAY database: downgrades to base then upgrades again."""

from alembic import command
from sqlalchemy import create_engine, inspect

from app.database import Base
from app.models import *  # noqa: F403 - registers every ORM table on Base.metadata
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


def test_0039_downgrade_refuses_while_a_reb_account_exists_and_never_deletes_it(
    migrated: None,
) -> None:
    """Rollback never silently removes users or access: with a committed REB account, downgrading below 0039 is refused."""
    import pytest
    from sqlalchemy import text

    cfg = alembic_config()
    engine = create_engine(URL)  # type: ignore[arg-type]
    try:
        with engine.begin() as c:
            uid = c.execute(
                text(
                    "INSERT INTO users (email, full_name, password_hash, organization_id) SELECT "
                    "'reb.downgrade@example.test', 'T', 'h', id FROM organizations WHERE code = 'BREB' RETURNING id"
                )
            ).scalar_one()
            c.execute(
                text(
                    "INSERT INTO user_roles (user_id, role_id) SELECT :u, id FROM roles WHERE name = 'REB_OPERATOR'"
                ),
                {"u": uid},
            )
        with pytest.raises(RuntimeError, match="REB role"):
            command.downgrade(cfg, "0038")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0039"
            assert (
                c.execute(text("SELECT count(*) FROM users WHERE id = :u"), {"u": uid}).scalar_one()
                == 1
            )
    finally:
        with engine.begin() as c:
            c.execute(text("DELETE FROM users WHERE email = 'reb.downgrade@example.test'"))
    command.downgrade(cfg, "0038")  # without REB accounts the downgrade is clean ...
    with engine.connect() as c:
        assert (
            c.execute(text("SELECT count(*) FROM roles WHERE name = 'REPORT_VIEWER'")).scalar_one()
            == 1
        )
        assert "organizations" not in inspect(engine).get_table_names()
    command.upgrade(cfg, "head")  # ... and repeatable
    engine.dispose()


def test_0039_refuses_to_upgrade_while_another_role_holds_a_permission_that_becomes_reserved(
    migrated: None,
) -> None:
    """Marking a permission reserved would silently take it away from that role: 0039 refuses and changes nothing."""
    import pytest
    from sqlalchemy import text

    cfg = alembic_config()
    command.downgrade(cfg, "0038")
    engine = create_engine(URL)  # type: ignore[arg-type]
    sql = (
        "FROM role_permissions WHERE role_id = (SELECT id FROM roles WHERE name = 'PBS_ADMIN') "
        "AND permission_id = (SELECT id FROM permissions WHERE code = 'audit:read')"
    )
    try:
        with engine.begin() as c:
            c.execute(
                text(
                    "INSERT INTO role_permissions (role_id, permission_id) SELECT r.id, p.id FROM roles r, permissions p "
                    "WHERE r.name = 'PBS_ADMIN' AND p.code = 'audit:read'"
                )
            )
        with pytest.raises(RuntimeError, match="becomes Super Admin reserved"):
            command.upgrade(cfg, "0039")
        with engine.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0038"
            assert (
                c.execute(text("SELECT count(*) " + sql)).scalar_one() == 1
            )  # nothing was taken away
    finally:
        with engine.begin() as c:
            c.execute(text("DELETE " + sql))
        command.upgrade(cfg, "head")
        engine.dispose()
