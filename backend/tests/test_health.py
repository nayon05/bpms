import os

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


def test_liveness_without_database() -> None:
    client = TestClient(create_app())
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
    assert "x-request-id" in r.headers


def test_unsafe_request_id_replaced() -> None:
    client = TestClient(create_app())
    r = client.get("/health", headers={"X-Request-ID": "bad id\n<script>"})
    assert r.headers["x-request-id"] != "bad id\n<script>"


@pytest.mark.integration
@pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="needs real PostgreSQL")
def test_readiness_against_real_postgres() -> None:
    # Run with DATABASE_URL pointing at a PostGIS-enabled DB (see README).
    r = TestClient(create_app()).get("/health/ready")
    assert r.status_code in (200, 503)
    assert "ready" in r.json()
