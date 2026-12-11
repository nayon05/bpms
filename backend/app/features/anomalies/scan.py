"""The ANOMALY_SCAN worker job: read recent entries, run the pure detector, store new flags.

Reads entries as currently stored (DRAFT excluded: a value still being typed is not evidence). Writes are
idempotent (unique index uq_anomaly_idempotent): re-running a scan, or two overlapping scans, cannot duplicate
a flag. A FLAT_RUN is stored as first detected (the evidence is immutable), so its end/length is the run as it
stood when it first reached the threshold.
U-8: the FLAT_RUN threshold is the configured version in force at the scan instant (`now`); every flag's `parameters` and the
scan's audit summary record its version number and minutes.
"""

import json
import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.context import RequestContext
from app.features.anomalies.service_flat_run import in_force as flat_run_in_force
from app.features.audit import service as audit
from app.jobs.queue import ClaimedJob
from app.jobs.states import NonRetryableError
from app.ml.anomaly import DETECTOR_VERSION, DetectorParams
from app.ml.anomaly_scan import SCAN_MEASURES, EntryRow, Flag, scan_rows, scan_window
from app.shared.timezone import business_today

log = logging.getLogger(__name__)
WORKER_CTX = RequestContext(user_agent="worker")
SCAN_STATUSES = ("SUBMITTED", "APPROVED", "CORRECTED", "LOCKED")
MAX_LOOKBACK_DAYS = 30


def fetch_rows(db: Session, date_from: Any, date_to: Any, pbs_id: int | None) -> list[EntryRow]:
    sql = (
        "SELECT feeder_id, pbs_id, period_start_at, "  # noqa: S608 - fixed column names (SCAN_MEASURES); values are bound
        "CAST(extract(epoch FROM period_end_at - period_start_at) / 60 AS integer) AS period_minutes, "
        + ", ".join(SCAN_MEASURES)
        + " "
        "FROM hourly_power_entries WHERE operational_date BETWEEN :d0 AND :d1 "
        "AND status IN ('SUBMITTED', 'APPROVED', 'CORRECTED', 'LOCKED') "
        + ("AND pbs_id = :p " if pbs_id is not None else "")
        + "ORDER BY feeder_id, period_start_at"
    )
    params: dict[str, Any] = {"d0": date_from, "d1": date_to}
    if pbs_id is not None:
        params["p"] = pbs_id
    return [
        EntryRow(
            r["feeder_id"],
            r["pbs_id"],
            r["period_start_at"],
            {m: r[m] for m in SCAN_MEASURES},
            int(r["period_minutes"]),
        )
        for r in db.execute(text(sql), params).mappings()
    ]


def insert_flags(db: Session, flags: list[Flag], params: DetectorParams) -> int:
    """Insert new flags; returns how many were new."""
    inserted = 0
    parameters = json.dumps(params.as_dict())
    for f in flags:
        d = f.detection
        row = db.execute(
            text("""
INSERT INTO anomaly_detections (pbs_id, feeder_id, measure, rule, ts_start, ts_end, observed, expected, score,
                                detector_version, parameters, detail)
VALUES (:p, :f, :m, :r, :ts, :te, :o, :e, :s, :v, CAST(:params AS jsonb), CAST(:detail AS jsonb))
ON CONFLICT (pbs_id, (COALESCE(feeder_id, 0)), measure, rule, ts_start, detector_version) DO NOTHING
RETURNING id"""),
            {
                "p": f.pbs_id,
                "f": f.feeder_id,
                "m": f.measure,
                "r": d.rule,
                "ts": d.ts_start,
                "te": d.ts_end,
                "o": Decimal(str(round(d.observed, 3))),
                "e": None if d.expected is None else Decimal(str(round(d.expected, 3))),
                "s": Decimal(str(round(d.score, 3))),
                "v": DETECTOR_VERSION,
                "params": parameters,
                "detail": json.dumps(d.detail),
            },
        ).first()
        inserted += int(row is not None)
    return inserted


def run_anomaly_scan_job(
    db: Session, job: ClaimedJob, settings: Settings, now: datetime | None = None
) -> dict[str, Any]:
    """Payload (all optional): {"lookback_days": 1..30, "pbs_id": int}."""
    lookback = int(job.payload.get("lookback_days", settings.anomaly_scan_lookback_days))
    if not 1 <= lookback <= MAX_LOOKBACK_DAYS:
        raise NonRetryableError(f"lookback_days must be 1..{MAX_LOOKBACK_DAYS}")
    pbs_id = job.payload.get("pbs_id")
    if pbs_id is not None and not isinstance(pbs_id, int):
        raise NonRetryableError("pbs_id must be an integer")
    tz = settings.business_timezone
    now = now or datetime.now(UTC)
    threshold = flat_run_in_force(db, now)
    params = DetectorParams(
        flat_run_minutes=threshold.threshold_minutes, flat_run_config_version=threshold.version_no
    )
    window = scan_window(business_today(tz, now), lookback, params.baseline_days, tz)
    rows = fetch_rows(db, window.fetch_from, window.fetch_to, pbs_id)
    flags = scan_rows(rows, params, tz, window.report_from)
    inserted = insert_flags(db, flags, params)
    summary = {
        "from": str(window.fetch_from),
        "to": str(window.fetch_to),
        "lookback_days": lookback,
        "pbs_id": pbs_id,
        "rows_read": len(rows),
        "flags_found": len(flags),
        "flags_new": inserted,
        "detector_version": DETECTOR_VERSION,
        "flat_run_minutes": params.flat_run_minutes,
        "flat_run_config_version": params.flat_run_config_version,
    }
    audit.record(
        db,
        WORKER_CTX,
        actor_user_id=None,
        action="anomaly.scan_completed",
        entity_type="anomaly_scan",
        entity_id=job.id,
        new=summary,
    )
    db.commit()
    log.info("anomaly scan: %s", summary)
    return summary
