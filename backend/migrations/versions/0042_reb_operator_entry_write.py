"""R1 amendment (owner, 2026-12-11): REB_OPERATOR may enter and submit hourly entries for every PBS.

* REB_OPERATOR gets `entries:write` and `entries:submit`, the same entry permissions as PBS_OPERATOR, with the role's ALL scope.
  It still cannot approve, correct, lock or unlock; D-03 (approver differs from submitter and latest corrector) is unchanged.
* Neither permission is Super Admin reserved, so the 0039 reserved-permission trigger accepts the mapping; the viewer-grant
  triggers concern REB_REPORT_VIEWER only.
* Downgrade removes exactly these two mappings. Entries a REB operator already made are kept as they are (history is never
  rewritten); the accounts simply lose the right to make more.

Revision ID: 0042
Revises: 0041
"""

from alembic import op

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None

ROLE = "REB_OPERATOR"
PERMS = ("entries:write", "entries:submit")
_PERMS_SQL = ", ".join(f"'{p}'" for p in PERMS)


def upgrade() -> None:
    c = op.get_bind()
    c.exec_driver_sql(
        "INSERT INTO role_permissions (role_id, permission_id) SELECT r.id, p.id FROM roles r "  # noqa: S608
        f"JOIN permissions p ON p.code IN ({_PERMS_SQL}) WHERE r.name = '{ROLE}' "
        "ON CONFLICT DO NOTHING"
    )
    n = c.exec_driver_sql(
        "SELECT count(*) FROM role_permissions rp JOIN roles r ON r.id = rp.role_id "  # noqa: S608
        f"JOIN permissions p ON p.id = rp.permission_id WHERE r.name = '{ROLE}' AND p.code IN ({_PERMS_SQL})"
    ).scalar_one()
    if n != len(PERMS):
        raise RuntimeError(
            f"0042: expected {len(PERMS)} REB_OPERATOR entry permissions, found {n}. Nothing was changed."
        )


def downgrade() -> None:
    op.get_bind().exec_driver_sql(
        "DELETE FROM role_permissions WHERE role_id = (SELECT id FROM roles WHERE name = 'REB_OPERATOR') "  # noqa: S608
        f"AND permission_id IN (SELECT id FROM permissions WHERE code IN ({_PERMS_SQL}))"
    )
