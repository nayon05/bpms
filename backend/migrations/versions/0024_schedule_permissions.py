"""Task 5: permissions for operational-time and TOU schedule administration.

* schedules:read and schedules:manage are granted to SUPER_ADMIN ONLY. No other role is touched.
* The service ALSO demands the SUPER_ADMIN role for every manage operation (a pure rule), so a custom role that is later
  granted schedules:manage still cannot change a schedule; schedules:read is a plain permission.
* Never edit 0007 / 0019: new permission seeds live in new revisions.

Downgrade removes the grants and the permissions. No percent signs: statements go through exec_driver_sql verbatim.

Revision ID: 0024
Revises: 0023
"""
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("INSERT INTO permissions (code) VALUES ('schedules:read'), ('schedules:manage')")
    c.exec_driver_sql("INSERT INTO role_permissions (role_id, permission_id) "
                      "SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code IN ('schedules:read', 'schedules:manage') "
                      "WHERE r.name = 'SUPER_ADMIN'")


def downgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("DELETE FROM role_permissions WHERE permission_id IN "
                      "(SELECT id FROM permissions WHERE code IN ('schedules:read', 'schedules:manage'))")
    c.exec_driver_sql("DELETE FROM permissions WHERE code IN ('schedules:read', 'schedules:manage')")
