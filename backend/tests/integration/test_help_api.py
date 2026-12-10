"""GET /api/v1/help/manual against a real database: the manual is chosen from the account's role IN THE DATABASE, sections follow
the permissions the role holds there now, and nothing in a request can select another role's manual."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from app.core.permissions import RoleName
from app.features.help import service
from app.features.help.manual import ROLE_MANUAL_FILES
from tests.integration.conftest import Seed
from tests.integration.helpers import login, make_user

URL = "/api/v1/help/manual"
PBS_ROLES = {"PBS_ADMIN", "PBS_OPERATOR", "PBS_REPORT_VIEWER"}


def _signed_in(client: TestClient, conn: Connection, seed: Seed, role: str) -> dict[str, str]:
    pbs_id = seed.pbs(seed.zone()) if role in PBS_ROLES else None
    email = f"{role.lower()}@example.test"
    make_user(conn, seed, email, role, pbs_id)
    r = login(client, email)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _written_roles() -> set[str]:
    return {
        role.value
        for role, name in ROLE_MANUAL_FILES.items()
        if (service.MANUALS_DIR / name).is_file()
    }


def _foreign_titles(own_role: str) -> list[str]:
    """Titles of every OTHER written manual: none of them may ever appear in this role's response."""
    out = []
    for role in _written_roles() - {own_role}:
        manual = service.load_manual(RoleName(role))
        assert manual is not None
        out.append(manual.title)
    return out


def test_requires_authentication(client: TestClient) -> None:
    assert client.get(URL).status_code == 401


@pytest.mark.parametrize("role", [r.value for r in RoleName])
def test_each_role_gets_only_its_own_manual_or_the_fallback(
    client: TestClient,
    conn: Connection,
    seed: Seed,
    role: str,
) -> None:
    r = client.get(URL, headers=_signed_in(client, conn, seed, role))
    assert r.status_code == 200, r.text
    body = r.json()
    if role in _written_roles():
        assert body["reason"] is None and body["manual"]["role"] == role
        assert all(
            "requires" not in s for s in body["manual"]["sections"]
        )  # internal markers are not sent
    else:
        assert body == {"manual": None, "reason": "not_available"}
    for title in _foreign_titles(role):
        assert title not in r.text


def test_nothing_in_the_request_selects_another_manual(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    headers = _signed_in(client, conn, seed, "PBS_OPERATOR")
    baseline = client.get(URL, headers=headers).json()
    for params in (
        {"role": "SUPER_ADMIN"},
        {"file": "super-admin.md"},
        {"manual": "../../core/permissions.py"},
    ):
        assert client.get(URL, params=params, headers=headers).json() == baseline
    assert client.get(URL, headers={**headers, "X-Role": "SUPER_ADMIN"}).json() == baseline
    for path in (
        f"{URL}/super-admin",
        f"{URL}/SUPER_ADMIN",
        "/api/v1/help/manuals",
        f"{URL}/../manual?role=SUPER_ADMIN",
    ):
        r = client.get(path, headers=headers)
        assert r.status_code == 404 or r.json() == baseline, path


def test_sections_follow_the_role_permissions_in_the_database(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    headers = _signed_in(client, conn, seed, "PBS_OPERATOR")
    before = {s["id"] for s in client.get(URL, headers=headers).json()["manual"]["sections"]}
    assert {
        "hourly-entry",
        "submitting-the-day-for-approval",
        "submitting-from-the-review-list",
    } <= before
    conn.execute(
        text(
            "DELETE FROM role_permissions WHERE role_id = (SELECT id FROM roles WHERE name = 'PBS_OPERATOR') "
            "AND permission_id IN (SELECT id FROM permissions WHERE code IN ('entries:submit', 'entries:write'))"
        )
    )
    after = {s["id"] for s in client.get(URL, headers=headers).json()["manual"]["sections"]}
    assert "submitting-from-the-review-list" not in after
    assert (
        not {"hourly-entry", "submitting-the-day-for-approval", "importing-a-csv-file"} & after
    )  # whole page hidden
    assert "entry-review" in after and after < before


def test_an_account_with_two_roles_gets_no_manual(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    headers = _signed_in(client, conn, seed, "PBS_OPERATOR")
    conn.execute(
        text(
            "INSERT INTO user_roles (user_id, role_id) SELECT u.id, r.id FROM users u, roles r "
            "WHERE u.email = 'pbs_operator@example.test' AND r.name = 'PBS_REPORT_VIEWER'"
        )
    )
    r = client.get(URL, headers=headers)
    assert r.status_code == 200 and r.json() == {"manual": None, "reason": "no_single_role"}


def test_a_temporary_password_must_be_changed_first(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    headers = _signed_in(client, conn, seed, "PBS_OPERATOR")
    conn.execute(
        text(
            "UPDATE users SET must_change_password = true WHERE email = 'pbs_operator@example.test'"
        )
    )
    r = client.get(URL, headers=headers)
    assert r.status_code == 403 and r.json()["error"]["code"] == "password_change_required"
