"""D4: a dedicated permission for reviewing anomaly flags.

Until now reviewing a flag required entries:approve, which tied two different decisions together: approving hourly
entries and judging whether an unusual-looking value deserves attention. anomalies:review is the separate permission.

* Granted to SUPER_ADMIN and PBS_ADMIN, the two roles that could review before (they held entries:approve), so no
  one loses the ability and nobody gains it: PBS_OPERATOR and REPORT_VIEWER still cannot review.
* entries:approve is NOT changed and no longer lets anyone review a flag.
* A role created later (see B9) can hold either permission independently.

Downgrade removes the grants and the permission; reviewing then falls back to the code that existed before this revision.
No percent signs: statements go through exec_driver_sql verbatim.

Revision ID: 0019
Revises: 0018
"""
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("INSERT INTO permissions (code) VALUES ('anomalies:review')")
    c.exec_driver_sql("INSERT INTO role_permissions (role_id, permission_id) "
                      "SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code = 'anomalies:review' "
                      "WHERE r.name IN ('SUPER_ADMIN', 'PBS_ADMIN')")


def downgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql("DELETE FROM role_permissions WHERE permission_id IN "
                      "(SELECT id FROM permissions WHERE code = 'anomalies:review')")
    c.exec_driver_sql("DELETE FROM permissions WHERE code = 'anomalies:review'")
