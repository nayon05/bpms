"""users: forced password change flag and per-account lockout counters.

* must_change_password: set when an administrator creates an account or resets a password (the person then
  holds a temporary password), cleared when the person changes it. Existing accounts start FALSE.
* failed_login_count / last_failed_login_at / locked_until: the per-account lockout state used by
  app.core.account_lockout. None of these columns holds a secret.
No '%' characters: statements go through exec_driver_sql verbatim.

Revision ID: 0015
Revises: 0014
"""
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql(
        "ALTER TABLE users "
        "ADD COLUMN must_change_password boolean NOT NULL DEFAULT false, "
        "ADD COLUMN failed_login_count integer NOT NULL DEFAULT 0, "
        "ADD COLUMN last_failed_login_at timestamptz, "
        "ADD COLUMN locked_until timestamptz, "
        "ADD CONSTRAINT ck_users_failed_login_count CHECK (failed_login_count >= 0)"
    )


def downgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql(
        "ALTER TABLE users "
        "DROP CONSTRAINT ck_users_failed_login_count, "
        "DROP COLUMN locked_until, "
        "DROP COLUMN last_failed_login_at, "
        "DROP COLUMN failed_login_count, "
        "DROP COLUMN must_change_password"
    )
