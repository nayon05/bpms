"""F8: GET /metrics in Prometheus text format, for a monitoring server (not for people or the browser app).

Access: `Authorization: Bearer <METRICS_TOKEN>`. With no token configured the endpoint does not exist (404), so enabling it is
a deliberate act. The token is compared in constant time and never logged. Content is operational only: counts, ages and
timestamps; no entry values, names or e-mail addresses.
"""

import hmac
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy import text

from app.config import Settings, get_settings
from app.core.exceptions import NotFound, Unauthorized
from app.core.metrics import HttpRecorder, Metric, gauge, render
from app.dependencies import Db
from app.features.forecasting.monitoring import pipeline_status

router = APIRouter(tags=["metrics"])
RECORDER = HttpRecorder()
CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
Cfg = Annotated[Settings, Depends(get_settings)]


def require_metrics_token(cfg: Cfg, authorization: Annotated[str | None, Header()] = None) -> None:
    if cfg.metrics_token is None:
        raise NotFound("Not found")
    scheme, _, supplied = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(
        supplied.encode(), cfg.metrics_token.encode()
    ):
        raise Unauthorized("Invalid metrics token")


def _ts(value: datetime | None) -> float | None:
    return None if value is None else value.timestamp()


def collect(db: Any, settings: Settings, now: datetime) -> list[Metric]:
    """Operational gauges from the same source as GET /forecasting/status (one definition of 'healthy'), plus HTTP stats."""
    s = pipeline_status(db, settings, now)
    out: list[Metric] = [
        gauge(
            "bpms_pipeline_healthy",
            "1 when no critical or warning alert is active.",
            1 if s["healthy"] else 0,
        ),
        gauge("bpms_active_models", "Models currently ACTIVE.", s["active_models"]),
        gauge("bpms_queue_ready_jobs", "Jobs queued and due now.", s["queue"]["queued_ready"]),
        gauge(
            "bpms_jobs_failed_24h",
            "Jobs that failed in the last 24 hours.",
            s["queue"]["failed_last_24h"],
        ),
    ]
    oldest = _ts(s["queue"]["oldest_ready_since"])
    if oldest is not None:
        out.append(
            gauge(
                "bpms_queue_oldest_ready_age_seconds",
                "Age of the oldest due queued job.",
                max(0.0, now.timestamp() - oldest),
            )
        )
    last = Metric(
        "bpms_last_success_timestamp_seconds",
        "Unix time of the last successful job (absent: never succeeded).",
        "gauge",
        tuple(
            ("", {"job": job}, ts)
            for job, ts in (
                ("forecast", _ts(s["last_forecast_success"])),
                ("train", _ts(s["last_train_success"])),
                ("anomaly_scan", _ts(s["last_anomaly_scan_success"])),
            )
            if ts is not None
        ),
    )
    out.append(last)
    out.append(
        Metric(
            "bpms_worker_last_seen_timestamp_seconds",
            "Unix time each worker last reported.",
            "gauge",
            tuple(
                ("", {"worker": w["worker_id"]}, w["last_seen_at"].timestamp())
                for w in s["workers"]
            ),
        )
    )
    by_sev: dict[str, int] = {"critical": 0, "warning": 0, "info": 0}
    for a in s["alerts"]:
        by_sev[a["severity"]] = by_sev.get(a["severity"], 0) + 1
    out.append(
        Metric(
            "bpms_alerts",
            "Active pipeline alerts by severity.",
            "gauge",
            tuple(("", {"severity": k}, float(v)) for k, v in sorted(by_sev.items())),
        )
    )
    open_flags = db.execute(
        text("SELECT count(*) FROM anomaly_detections WHERE status = 'OPEN'")
    ).scalar_one()
    out.append(gauge("bpms_anomaly_flags_open", "Anomaly flags awaiting review.", int(open_flags)))
    out.extend(RECORDER.metrics())
    return out


@router.get("/metrics", include_in_schema=False, dependencies=[Depends(require_metrics_token)])
def metrics(db: Db, cfg: Cfg) -> Response:
    return Response(
        content=render(collect(db, cfg, datetime.now(UTC))),
        media_type=CONTENT_TYPE,
        headers={"Cache-Control": "no-store"},
    )
