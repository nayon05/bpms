from sqlalchemy import Connection, text

from app.core.permissions import ROLE_PERMISSIONS, Perm


def test_db_permissions_match_code(conn: Connection) -> None:
    codes = {r[0] for r in conn.execute(text("SELECT code FROM permissions"))}
    assert codes == {p.value for p in Perm}
    rows = conn.execute(
        text(
            "SELECT r.name, p.code FROM role_permissions rp "
            "JOIN roles r ON r.id=rp.role_id JOIN permissions p ON p.id=rp.permission_id"
        )
    ).all()
    assert {(a, b) for a, b in rows} == {
        (r.value, p.value) for r, ps in ROLE_PERMISSIONS.items() for p in ps
    }
