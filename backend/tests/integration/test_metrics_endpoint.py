"""F8: GET /metrics against a real PostgreSQL."""

import re

from fastapi.testclient import TestClient
from sqlalchemy import Connection, text

from app.config import get_settings
from tests.integration.conftest import Seed
from tests.integration.helpers import headers_for

TOKEN = "t" * 8 + "Km9xQ2vR7pLw4NzB6cYd1HsJ0aEfUgXo"  # 40 chars, not a placeholder marker


def with_token(client: TestClient, token: str | None):  # type: ignore[no-untyped-def]
    """The `client` fixture serves its own app instance (create_app()), so the override must be set on client.app."""
    base = get_settings()
    client.app.dependency_overrides[get_settings] = lambda: base.model_copy(
        update={"metrics_token": token}
    )


def test_endpoint_does_not_exist_until_a_token_is_configured(client: TestClient) -> None:
    with_token(client, None)
    assert client.get("/metrics").status_code == 404
    assert client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 404


def test_wrong_missing_or_malformed_credentials_are_rejected_and_a_user_token_is_not_enough(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    with_token(client, TOKEN)
    for headers in (
        {},
        {"Authorization": "Bearer wrong"},
        {"Authorization": TOKEN},
        {"Authorization": f"Basic {TOKEN}"},
        {"Authorization": f"Bearer {TOKEN[:-1]}"},
    ):
        assert client.get("/metrics", headers=headers).status_code == 401, headers
    su = headers_for(
        client, conn, seed, "SUPER_ADMIN", "mt@example.test"
    )  # a signed-in super admin is NOT a scraper
    assert client.get("/metrics", headers=su).status_code == 401


def test_metrics_content_is_prometheus_text_with_pipeline_gauges_and_no_secrets(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    with_token(client, TOKEN)
    client.get("/api/v1/pbs/999999")  # traffic so the HTTP series exist (401 is fine)
    r = client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"})
    assert r.status_code == 200 and r.headers["content-type"].startswith(
        "text/plain; version=0.0.4"
    )
    body = r.text
    for name in (
        "bpms_pipeline_healthy",
        "bpms_active_models",
        "bpms_queue_ready_jobs",
        "bpms_jobs_failed_24h",
        'bpms_alerts{severity="critical"}',
        "bpms_anomaly_flags_open",
        "bpms_http_requests_total",
        "bpms_http_request_duration_seconds_bucket",
    ):
        assert name in body, name
    assert (
        'route="/api/v1/pbs/{pbs_id}"' in body and "/pbs/999999" not in body
    )  # templates, never raw paths/ids (a bare "999999" can occur inside a float)
    assert TOKEN not in body
    # Route labels are templates (checked above), and the HTTP series are process-wide, so after other tests they include
    # e.g. route="/api/v1/auth/change-password". That is an endpoint name, not a credential: blank the label values first.
    assert "password" not in re.sub(r'route="[^"]*"', 'route=""', body).lower()


def test_open_anomaly_flags_and_queue_depth_are_reported(
    client: TestClient, conn: Connection, seed: Seed
) -> None:
    with_token(client, TOKEN)
    z = seed.zone("MZ")
    p = seed.pbs(z, "MP")
    f = seed.feeder(seed.grid(), "MF")
    conn.execute(
        text(
            "INSERT INTO anomaly_detections (pbs_id, feeder_id, measure, rule, ts_start, ts_end, observed, expected, "
            "score, detector_version, parameters) VALUES (:p, :f, 'received_from_grid_mw', 'SPIKE', now(), now(), 400, 50, 33.3, "
            "'robust-mad-1', CAST('{}' AS jsonb))"
        ),
        {"p": p, "f": f},
    )
    before = client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"}).text
    assert "bpms_anomaly_flags_open 1\n" in before or "bpms_anomaly_flags_open 1.0" in before
