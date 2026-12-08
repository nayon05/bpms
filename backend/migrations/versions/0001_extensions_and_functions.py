"""extensions and shared trigger functions

Revision ID: 0001
Revises:
"""
from alembic import op
import sqlalchemy as sa


def _run(*statements: str) -> None:
    # One statement per execute: avoids multi-statement problems with the driver.
    for s in statements:
        op.execute(sa.text(s))


revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Requires sufficient privileges. If this fails, STOP and report: do not weaken integrity.
    _run(
        "CREATE EXTENSION IF NOT EXISTS postgis",
        "CREATE EXTENSION IF NOT EXISTS btree_gist",
        """
        CREATE FUNCTION set_updated_at() RETURNS trigger AS $$
        BEGIN
          NEW.updated_at = now();
          RETURN NEW;
        END $$ LANGUAGE plpgsql
        """,
        """
        CREATE FUNCTION forbid_modification() RETURNS trigger AS $$
        BEGIN
          RAISE EXCEPTION USING
            MESSAGE = TG_TABLE_NAME || ' is append-only: ' || TG_OP || ' is not allowed',
            ERRCODE = 'restrict_violation';
        END $$ LANGUAGE plpgsql
        """,
    )


def downgrade() -> None:
    # Extensions are intentionally NOT dropped (they may be shared with other databases/schemas).
    _run("DROP FUNCTION forbid_modification()", "DROP FUNCTION set_updated_at()")
