"""Scheduled drift check: PURE rules (no database, no settings, no clock).

The scheduled job (app.features.forecasting.drift_check) reuses app.ml.drift for the actual comparison; this module only decides
what to STORE and how to SUMMARISE it, so that "unassessed" can never be mistaken for "healthy":

* DRIFT_DETECTED         at least one warning finding (advisory).
* NO_DRIFT               the model WAS assessed against its training range and nothing was flagged.
* INSUFFICIENT_LIVE_DATA scored forecasts exist but fewer than the policy minimum.
* NO_SCORED_FORECASTS    no forecast in the window could be scored (none exist, or none had a usable actual).
* NO_TRAINING_BASELINE   the model has no stored evaluation.
* NO_TRAINING_RANGE      too few training weeks to know a normal error range (error was NOT judged).
* CHECK_FAILED           the check itself failed for this model (sanitized error stored).

Everything here is monitoring. Nothing in it changes a model, blocks a forecast or starts training.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from app.ml.drift import INFO, WARNING

DRIFT_DETECTED = "DRIFT_DETECTED"
NO_DRIFT = "NO_DRIFT"
INSUFFICIENT_LIVE_DATA = "INSUFFICIENT_LIVE_DATA"
NO_SCORED_FORECASTS = "NO_SCORED_FORECASTS"
NO_TRAINING_BASELINE = "NO_TRAINING_BASELINE"
NO_TRAINING_RANGE = "NO_TRAINING_RANGE"
CHECK_FAILED = "CHECK_FAILED"

RESULT_STATUSES = (
    DRIFT_DETECTED,
    NO_DRIFT,
    INSUFFICIENT_LIVE_DATA,
    NO_SCORED_FORECASTS,
    NO_TRAINING_BASELINE,
    NO_TRAINING_RANGE,
    CHECK_FAILED,
)
ASSESSED = (
    DRIFT_DETECTED,
    NO_DRIFT,
)  # the only statuses meaning "the model was actually compared with training"

# Pipeline monitoring states for the scheduled check as a whole (never derived from the absence of findings).
MON_NEVER_RUN, MON_OK, MON_STALE, MON_FAILED = "NEVER_RUN", "OK", "STALE", "FAILED"

DETECTOR_VERSION = "drift-1"  # bump when app/ml/drift.py changes what it reports, so stored results stay interpretable
MAX_ERROR_CHARS = 300
MAX_STATUS_MODELS = 50


def classify(findings: list[dict[str, Any]], n_matched: int) -> str:
    """Result status for one model from the detector's findings and its scored-forecast count."""
    codes = {f.get("code") for f in findings}
    if any(f.get("severity") == WARNING for f in findings):
        return DRIFT_DETECTED
    if "NO_TRAINING_BASELINE" in codes:
        return NO_TRAINING_BASELINE
    if "INSUFFICIENT_LIVE_DATA" in codes:
        return NO_SCORED_FORECASTS if n_matched <= 0 else INSUFFICIENT_LIVE_DATA
    if "NO_TRAINING_RANGE" in codes:
        return NO_TRAINING_RANGE
    return NO_DRIFT


def check_window(check_date: date, window_days: int) -> tuple[date, date]:
    """Inclusive business-date window of `window_days` days ending on `check_date` (fixed per scheduled run, so a retry repeats it)."""
    if window_days < 1:
        raise ValueError("window_days must be at least 1")
    return check_date - timedelta(days=window_days - 1), check_date


def sanitize_error(exc: BaseException) -> str:
    """Exception class and a short single-line message; no traceback, no file paths, bounded length."""
    msg = " ".join(str(exc).split())
    return f"{type(exc).__name__}: {msg}"[:MAX_ERROR_CHARS]


def live_metrics(group: dict[str, Any] | None) -> dict[str, Any]:
    """The few numbers worth storing from the model's all-horizon accuracy group (None when nothing was scored)."""
    if not group:
        return {}
    keys = ("n_forecasts", "n_matched", "wape", "bias_pct", "n_interval", "interval_coverage")
    return {k: group.get(k) for k in keys}


def row_for(
    model_version_id: int, findings: list[dict[str, Any]], group: dict[str, Any] | None
) -> dict[str, Any]:
    n = int((group or {}).get("n_matched") or 0)
    return {
        "result_status": classify(findings, n),
        "n_matched": n,
        "n_forecasts": int((group or {}).get("n_forecasts") or 0),
        "n_interval": int((group or {}).get("n_interval") or 0),
        "live_metrics": live_metrics(group),
        "findings": list(findings),
    }


def failed_row(exc: BaseException) -> dict[str, Any]:
    return {
        "result_status": CHECK_FAILED,
        "n_matched": 0,
        "n_forecasts": 0,
        "n_interval": 0,
        "live_metrics": {},
        "findings": [],
        "error": sanitize_error(exc),
    }


def no_forecast_findings(
    model_version_id: int, evaluation: dict[str, Any] | None, policy_min_matched: int
) -> list[dict[str, Any]]:
    """A model with nothing to score is reported as unassessed (never as 'no drift')."""
    if not isinstance(evaluation, dict) or not evaluation:
        return [
            {
                "code": "NO_TRAINING_BASELINE",
                "severity": INFO,
                "model_version_id": model_version_id,
                "message": "This model has no stored evaluation, so its live behaviour cannot be compared with training.",
                "observed": None,
                "expected": None,
                "n": None,
            }
        ]
    return [
        {
            "code": "INSUFFICIENT_LIVE_DATA",
            "severity": INFO,
            "model_version_id": model_version_id,
            "message": f"No scored forecast in this window (need {policy_min_matched}); drift cannot be assessed yet.",
            "observed": 0.0,
            "expected": float(policy_min_matched),
            "n": 0,
        }
    ]


def monitoring_state(
    *,
    jobs_seen: bool,
    last_success_at: Any,
    last_job_status: str | None,
    last_job_finished_at: Any,
    now: Any,
    stale_after_hours: int,
) -> str:
    """Whether the SCHEDULED CHECK itself is trustworthy. Independent of how many findings exist."""
    if not jobs_seen and last_success_at is None:
        return MON_NEVER_RUN
    if last_job_status == "FAILED" and (
        last_success_at is None
        or (last_job_finished_at is not None and last_job_finished_at > last_success_at)
    ):
        return MON_FAILED
    if last_success_at is None or now - last_success_at > timedelta(hours=stale_after_hours):
        return MON_STALE
    return MON_OK


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts by result status over the latest row of each model, and the models to show (warnings first, bounded)."""
    counts = {s: 0 for s in RESULT_STATUSES}
    for r in rows:
        if r.get("result_status") in counts:
            counts[r["result_status"]] += 1
    order = {DRIFT_DETECTED: 0, CHECK_FAILED: 1}
    shown = sorted(
        rows,
        key=lambda r: (
            order.get(str(r.get("result_status")), 2),
            int(r.get("model_version_id") or 0),
        ),
    )[:MAX_STATUS_MODELS]
    return {
        "models_checked": len(rows),
        "counts": counts,
        "models_shown": len(shown),
        "models": shown,
        "models_with_warnings": counts[DRIFT_DETECTED],
    }


_FINDING_KEYS = ("code", "severity", "model_version_id", "message", "observed", "expected", "n")


def clean_findings(raw: Any) -> list[dict[str, Any]]:
    """Stored findings as the API will show them. Anything that is not a well-formed finding is dropped (never trusted, never raised on):
    a bad stored value must not break the status page or invent a warning, so a non-string severity becomes a quiet 'info'."""
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for f in raw:
        if not isinstance(f, dict) or not isinstance(f.get("code"), str):
            continue
        item = {k: f.get(k) for k in _FINDING_KEYS}
        item["severity"] = item["severity"] if isinstance(item["severity"], str) else INFO
        item["message"] = str(item["message"] or "")[:400]
        out.append(item)
    return out


def advice_text() -> str:
    return (
        "Drift findings are advisory monitoring signals comparing recent live forecasts with each model's own training-time evaluation. "
        "They never change a model's status, block forecasts, promote or retrain a model, and are not acceptance criteria."
    )
