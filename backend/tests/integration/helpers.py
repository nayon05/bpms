from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from app.core.security import hash_password
from tests.integration.conftest import Seed

PW = "correct horse battery staple"


def make_user(conn: Connection, seed: Seed, email: str, role: str, pbs_id: int | None = None,
              active: bool = True) -> int:
    uid = seed.one("INSERT INTO users (email, full_name, password_hash, pbs_id, is_active) "
                   "VALUES (:e,'T',:h,:p,:a) RETURNING id", e=email, h=hash_password(PW), p=pbs_id, a=active)
    conn.execute(text("INSERT INTO user_roles (user_id, role_id) SELECT :u, id FROM roles WHERE name=:r"),
                 {"u": uid, "r": role})
    return uid


def login(client: TestClient, email: str, password: str = PW):  # type: ignore[no-untyped-def]
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def headers_for(client: TestClient, conn: Connection, seed: Seed, role: str, email: str,
                pbs_id: int | None = None) -> dict[str, str]:
    make_user(conn, seed, email, role, pbs_id)
    token = login(client, email).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
