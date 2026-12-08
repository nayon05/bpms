"""append-only audit_logs

Revision ID: 0006
Revises: 0005
"""
from alembic import op
import sqlalchemy as sa


def _run(*statements: str) -> None:
    for s in statements:
        op.execute(sa.text(s))


revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    _run(
        """CREATE TABLE audit_logs (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          occurred_at timestamptz NOT NULL DEFAULT now(),
          actor_user_id bigint REFERENCES users(id) ON DELETE RESTRICT,
          action varchar(100) NOT NULL, entity_type varchar(100) NOT NULL, entity_id varchar(100),
          old_values jsonb, new_values jsonb,
          ip_address inet, user_agent varchar(500), request_id varchar(64))""",
        "CREATE INDEX ix_audit_occurred_at ON audit_logs (occurred_at)",
        "CREATE INDEX ix_audit_entity ON audit_logs (entity_type, entity_id)",
        "CREATE INDEX ix_audit_actor ON audit_logs (actor_user_id)",
        """CREATE TRIGGER trg_audit_append_only BEFORE UPDATE OR DELETE ON audit_logs
           FOR EACH ROW EXECUTE FUNCTION forbid_modification()""",
        """CREATE TRIGGER trg_audit_no_truncate BEFORE TRUNCATE ON audit_logs
           FOR EACH STATEMENT EXECUTE FUNCTION forbid_modification()""",
        # Defense in depth (see docs/database-schema.md): also REVOKE UPDATE/DELETE/TRUNCATE from the
        # application DB role. A table owner or superuser can still bypass triggers.
    )


def downgrade() -> None:
    _run("DROP TABLE audit_logs")
