"""users, roles, permissions (+ seed the four initial roles)

Revision ID: 0003
Revises: 0002
"""
from alembic import op
import sqlalchemy as sa


def _run(*statements: str) -> None:
    # One statement per execute: avoids multi-statement problems with the driver.
    for s in statements:
        op.execute(sa.text(s))


revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    _run(
        """CREATE TABLE users (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          email varchar(255) NOT NULL, full_name varchar(200) NOT NULL,
          password_hash varchar(255) NOT NULL,
          pbs_id bigint REFERENCES pbs(id) ON DELETE RESTRICT,  -- NULL allowed (SUPER_ADMIN)
          is_active boolean NOT NULL DEFAULT true,
          created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now())""",
        "CREATE UNIQUE INDEX uq_users_email_lower ON users (lower(email))",
        "CREATE INDEX ix_users_pbs_id ON users (pbs_id)",
        """CREATE TABLE roles (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          name varchar(64) NOT NULL UNIQUE, description varchar(500))""",
        """CREATE TABLE permissions (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          code varchar(100) NOT NULL UNIQUE, description varchar(500))""",
        """CREATE TABLE user_roles (
          user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          role_id bigint NOT NULL REFERENCES roles(id) ON DELETE RESTRICT,
          PRIMARY KEY (user_id, role_id))""",
        """CREATE TABLE role_permissions (
          role_id bigint NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
          permission_id bigint NOT NULL REFERENCES permissions(id) ON DELETE RESTRICT,
          PRIMARY KEY (role_id, permission_id))""",
        "CREATE TRIGGER trg_users_updated_at BEFORE UPDATE ON users "
        "FOR EACH ROW EXECUTE FUNCTION set_updated_at()",
        """INSERT INTO roles (name, description) VALUES
          ('SUPER_ADMIN', 'Full system access; may have no PBS'),
          ('PBS_ADMIN', 'Administers one PBS'),
          ('PBS_OPERATOR', 'Enters and submits data for one PBS'),
          ('REPORT_VIEWER', 'Read-only reporting (scope pending business decision)')""",
        # Permissions and role-permission mapping are seeded in Phase 3 with the permission checks.
    )


def downgrade() -> None:
    _run("DROP TABLE role_permissions", "DROP TABLE user_roles", "DROP TABLE permissions",
         "DROP TABLE roles", "DROP TABLE users")
