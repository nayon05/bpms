"""GET /api/v1/meta against a real database (auth is DB-backed)."""

from fastapi.testclient import TestClient
from sqlalchemy import Connection

from app.config import Settings, get_settings
from tests.integration.conftest import Seed
from tests.integration.helpers import login, make_user


def _auth(client: TestClient, email: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {login(client, email).json()['access_token']}"}


def test_requires_authentication(client: TestClient) -> None:
    assert client.get("/api/v1/meta").status_code == 401


def test_any_signed_in_user_gets_only_the_policy_flags(
    client: TestClient,
    conn: Connection,
    seed: Seed,
) -> None:
    make_user(conn, seed, "v@example.test", "PBS_REPORT_VIEWER")
    r = client.get("/api/v1/meta", headers=_auth(client, "v@example.test"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {
        "business_timezone",
        "bulk_entry_max_items",
        "target_approval_require_distinct_user",
        "report_default_statuses",
        "eligibility_policy_version",  # D-02: the central policy in force
    }
    text = r.text.lower()
    for forbidden in ("secret", "password", "database", "postgresql", "artifact"):
        assert forbidden not in text


def test_reflects_the_configured_policy(client: TestClient, conn: Connection, seed: Seed) -> None:
    make_user(conn, seed, "s@example.test", "SUPER_ADMIN")
    headers = _auth(client, "s@example.test")
    patched: Settings = get_settings().model_copy(
        update={"target_approval_require_distinct_user": True, "bulk_entry_max_items": 25},
    )
    client.app.dependency_overrides[get_settings] = lambda: patched  # type: ignore[attr-defined]
    try:
        body = client.get("/api/v1/meta", headers=headers).json()
    finally:
        client.app.dependency_overrides.pop(get_settings, None)  # type: ignore[attr-defined]
    assert (
        body["target_approval_require_distinct_user"] is True and body["bulk_entry_max_items"] == 25
    )
