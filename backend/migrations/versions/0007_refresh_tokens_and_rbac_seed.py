"""refresh_tokens; seed permissions and role_permissions

The seed below is a literal copy of app.core.permissions.ROLE_PERMISSIONS at the time of writing
(generated, then reviewed). tests/integration/test_rbac_seed.py asserts the DB matches the code.
Future permission changes belong in NEW revisions, never edits to this one.

Revision ID: 0007
Revises: 0006
"""
from alembic import op
import sqlalchemy as sa


def _run(*statements: str) -> None:
    for s in statements:
        op.execute(sa.text(s))


revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    _run(
        """CREATE TABLE refresh_tokens (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          token_hash varchar(64) NOT NULL,
          family_id uuid NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          expires_at timestamptz NOT NULL,
          revoked_at timestamptz,
          ip_address inet, user_agent varchar(500),
          CONSTRAINT uq_refresh_token_hash UNIQUE (token_hash))""",
        "CREATE INDEX ix_refresh_user ON refresh_tokens (user_id)",
        "CREATE INDEX ix_refresh_family ON refresh_tokens (family_id)",
        """INSERT INTO permissions (code) VALUES
          ('users:read'),
          ('users:manage'),
          ('master_data:read'),
          ('master_data:manage'),
          ('entries:read'),
          ('entries:write'),
          ('entries:submit'),
          ('entries:approve'),
          ('entries:correct'),
          ('entries:lock'),
          ('entries:unlock'),
          ('reports:read'),
          ('audit:read'),
          ('forecast:read'),
          ('forecast:train'),
          ('forecast:promote')""",
        """INSERT INTO role_permissions (role_id, permission_id)
          SELECT r.id, p.id FROM (VALUES
          ('SUPER_ADMIN', 'audit:read'),
          ('SUPER_ADMIN', 'entries:approve'),
          ('SUPER_ADMIN', 'entries:correct'),
          ('SUPER_ADMIN', 'entries:lock'),
          ('SUPER_ADMIN', 'entries:read'),
          ('SUPER_ADMIN', 'entries:submit'),
          ('SUPER_ADMIN', 'entries:unlock'),
          ('SUPER_ADMIN', 'entries:write'),
          ('SUPER_ADMIN', 'forecast:promote'),
          ('SUPER_ADMIN', 'forecast:read'),
          ('SUPER_ADMIN', 'forecast:train'),
          ('SUPER_ADMIN', 'master_data:manage'),
          ('SUPER_ADMIN', 'master_data:read'),
          ('SUPER_ADMIN', 'reports:read'),
          ('SUPER_ADMIN', 'users:manage'),
          ('SUPER_ADMIN', 'users:read'),
          ('PBS_ADMIN', 'entries:approve'),
          ('PBS_ADMIN', 'entries:correct'),
          ('PBS_ADMIN', 'entries:lock'),
          ('PBS_ADMIN', 'entries:read'),
          ('PBS_ADMIN', 'entries:submit'),
          ('PBS_ADMIN', 'entries:write'),
          ('PBS_ADMIN', 'forecast:read'),
          ('PBS_ADMIN', 'master_data:read'),
          ('PBS_ADMIN', 'reports:read'),
          ('PBS_ADMIN', 'users:manage'),
          ('PBS_ADMIN', 'users:read'),
          ('PBS_OPERATOR', 'entries:read'),
          ('PBS_OPERATOR', 'entries:submit'),
          ('PBS_OPERATOR', 'entries:write'),
          ('PBS_OPERATOR', 'forecast:read'),
          ('PBS_OPERATOR', 'master_data:read'),
          ('PBS_OPERATOR', 'reports:read'),
          ('REPORT_VIEWER', 'entries:read'),
          ('REPORT_VIEWER', 'forecast:read'),
          ('REPORT_VIEWER', 'master_data:read'),
          ('REPORT_VIEWER', 'reports:read')
          ) AS m(role_name, perm_code)
          JOIN roles r ON r.name = m.role_name
          JOIN permissions p ON p.code = m.perm_code""",
    )


def downgrade() -> None:
    _run("DELETE FROM role_permissions", "DELETE FROM permissions", "DROP TABLE refresh_tokens")
